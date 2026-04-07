"""
Основной класс модели транспортных потоков.

Реализует:
- Загрузку дорожной сети
- Расчёт состояний наблюдаемых сегментов
- Распространение по графу (LWR модель)
- Физические проверки
"""

import json
import math
from typing import Dict, List, Optional, Tuple
from collections import deque
from statistics import median

from .config import Config, RoadType
from .fundamental_diagram import FundamentalDiagram
from .models import TrafficGraph, RoadSegment, GeoPoint, TurnMatrix, Intersection
from .api_parser import PublicTransportAPIParser, TransportObservation


class TrafficModel:
    """
    Макроскопическая модель транспортных потоков на основе LWR.
    
    Реализует:
    - Закон сохранения: ∂k/∂t + ∂q/∂x = 0 (формула 1.3)
    - Фундаментальную диаграмму де Ромпа (формулы 3.6, 3.7, 3.8)
    - Распространение потоков через перекрёстки (формулы 2.3, 2.4)
    """
    
    def __init__(self):
        self.graph: Optional[TrafficGraph] = None
        self.api_parser: Optional[PublicTransportAPIParser] = None
        self.observed_states: Dict[int, dict] = {}
        self.all_states: Dict[int, dict] = {}
    
    def load_network(self, segments_path: str, intersections_path: Optional[str] = None):
        """
        Загрузка дорожной сети из файлов.
        
        Args:
            segments_path: Путь к файлу с сегментами (JSON)
            intersections_path: Путь к файлу с перекрёстками (опционально)
        """
        self.graph = TrafficGraph()
        
        # Загрузка сегментов
        with open(segments_path, 'r', encoding='utf-8') as f:
            segments_data = json.load(f)
        
        for seg in segments_data:
            segment = RoadSegment(
                segment_id=int(seg.get('segment_id', seg.get('id', 0))),
                name=seg.get('name', seg.get('street', '')),
                road_type=seg.get('road_type', seg.get('type', 'default')),
                lanes=int(seg.get('lanes', seg.get('num_lanes', 1))),
                length_m=float(seg.get('length_m', seg.get('length', 100))),
                from_node=int(seg.get('from_node', seg.get('start_node', 0))),
                to_node=int(seg.get('to_node', seg.get('end_node', 0))),
            )
            
            # Координаты
            if 'start_lat' in seg and 'start_lon' in seg:
                segment.start = GeoPoint(
                    lat=float(seg['start_lat']),
                    lon=float(seg['start_lon'])
                )
            if 'end_lat' in seg and 'end_lon' in seg:
                segment.end = GeoPoint(
                    lat=float(seg['end_lat']),
                    lon=float(seg['end_lon'])
                )
            
            self.graph.add_segment(segment)
        
        # Загрузка перекрёстков (если есть)
        if intersections_path:
            with open(intersections_path, 'r', encoding='utf-8') as f:
                intersections_data = json.load(f)
            
            for node in intersections_data:
                intersection = Intersection(
                    node_id=int(node.get('node_id', node.get('id', 0))),
                    lat=float(node.get('lat', 0)),
                    lon=float(node.get('lon', 0)),
                    incoming=node.get('incoming', []),
                    outgoing=node.get('outgoing', [])
                )
                self.graph.add_intersection(intersection)
        
        print(f"Загружено {len(self.graph.segments)} сегментов")
        if self.graph.intersections:
            print(f"Загружено {len(self.graph.intersections)} перекрёстков")
        
        # Инициализация фоновых состояний
        self._init_background_states()
    
    def _init_background_states(self):
        """Инициализация фоновых состояний всех сегментов."""
        if self.graph is None:
            return
        
        self.graph.reset_all_states()
    
    def run(self, observations: Optional[List[TransportObservation]] = None, 
            mock_mode: bool = True) -> Dict[int, dict]:
        """
        Запуск модели.
        
        Args:
            observations: Наблюдения транспорта (если None, используется mock)
            mock_mode: Если True и observations=None, генерировать тестовые данные
            
        Returns:
            Словарь состояний всех сегментов
        """
        if self.graph is None:
            raise ValueError("Сначала загрузите сеть через load_network()")
        
        # Шаг 1: Сбор данных (3 цикла)
        if observations is None:
            if mock_mode:
                self.api_parser = PublicTransportAPIParser(mock_mode=True)
                cycles = self.api_parser.collect_cycles()
                
                # Агрегация по всем циклам
                observations = []
                for cycle_data in cycles:
                    observations.extend(cycle_data)
            else:
                observations = []
        
        # Шаг 2: Агрегация скоростей по сегментам
        segment_speeds = self._aggregate_observations(observations)
        
        # Шаг 3: Расчёт наблюдаемых сегментов
        observed_states = self._compute_observed_states(segment_speeds)
        self.observed_states = observed_states
        
        # Шаг 4: Применение наблюдаемых состояний к графу
        self._apply_observed_states(observed_states)
        
        # Шаг 5: Распространение по графу (LWR)
        self._propagate_lwr()
        
        # Шаг 6: Физические проверки
        self._validate_physical_consistency()
        
        # Сбор результатов
        self.all_states = {
            seg_id: seg.to_dict() 
            for seg_id, seg in self.graph.segments.items()
        }
        
        return self.all_states
    
    def _aggregate_observations(
        self, 
        observations: List[TransportObservation]
    ) -> Dict[int, List[float]]:
        """
        Агрегация наблюдений по сегментам.
        
        Фильтрация скоростей < 5 км/ч (остановки, светофоры, ошибки GPS).
        """
        segment_speeds: Dict[int, List[float]] = {}
        
        for obs in observations:
            # Фильтр по минимальной скорости
            if obs.speed < Config.MIN_VALID_SPEED_KMH:
                continue
            
            # Маппинг к сегменту
            point = GeoPoint(lat=obs.lat, lon=obs.lon)
            seg_id = self.graph.match_point_to_segment(point, Config.MATCH_THRESHOLD_M)
            
            if seg_id is not None:
                if seg_id not in segment_speeds:
                    segment_speeds[seg_id] = []
                segment_speeds[seg_id].append(obs.speed)
        
        print(f"Агрегировано {len(segment_speeds)} наблюдаемых сегментов")
        return segment_speeds
    
    def _compute_observed_states(
        self, 
        segment_speeds: Dict[int, List[float]]
    ) -> Dict[int, dict]:
        """
        Расчёт состояний для наблюдаемых сегментов.
        
        Для каждого сегмента:
        1. Вычисляется медианная скорость
        2. По FD вычисляется плотность k(u)
        3. Проверяется физическая согласованность
        """
        observed = {}
        
        for seg_id, speeds in segment_speeds.items():
            if not speeds:
                continue
            
            segment = self.graph.segments.get(seg_id)
            if segment is None:
                continue
            
            # Медианная скорость
            u_median = median(speeds)
            
            # Фундаментальная диаграмма для этого типа дороги
            fd = FundamentalDiagram(segment.road_type, lanes=segment.lanes)
            
            # Плотность из скорости (формула 3.8)
            k = fd.density_from_speed(u_median)
            
            # Пересчёт на общий поток (ОТ → все ТС)
            # k_total = k_pt / ρ, где ρ = 0.05 (доля ОТ)
            k_total = k / Config.PT_SHARE_RATIO
            
            # Ограничение максимальной плотности
            k_total = min(k_total, fd.kj)
            
            # Скорость из плотности (формула 3.6)
            u = fd.speed_from_density(k_total)
            
            # Поток (формула 1.1)
            q = k_total * u
            
            # Балл загруженности
            score = fd.congestion_score(k=k_total)
            
            observed[seg_id] = {
                'density': k_total,
                'speed': u,
                'flow': q,
                'score': score,
                'pt_count': len(speeds),
                'pt_median_speed': u_median,
            }
        
        return observed
    
    def _apply_observed_states(self, observed_states: Dict[int, dict]):
        """Применение наблюдаемых состояний к сегментам графа."""
        for seg_id, state in observed_states.items():
            segment = self.graph.segments.get(seg_id)
            if segment is None:
                continue
            
            segment.density = state['density']
            segment.speed = state['speed']
            segment.flow = state['flow']
            segment.congestion_score = state['score']
            segment.observed = True
            segment.pt_count = state['pt_count']
            segment.pt_median_speed = state['pt_median_speed']
    
    def _propagate_lwr(self):
        """
        Распространение состояний по графу на основе LWR модели.
        
        Закон сохранения: ∂k/∂t + ∂q/∂x = 0
        
        Алгоритм:
        1. Инициализация очереди наблюдаемыми сегментами
        2. Для каждого сегмента вычисляем исходящий поток
        3. Распределяем поток по следующим сегментам через матрицу поворотов
        4. Решаем квадратное уравнение для нахождения новой плотности
        """
        # Очередь сегментов для обработки
        queue = deque()
        visited = set()
        
        # Добавляем наблюдаемые сегменты
        for seg_id, segment in self.graph.segments.items():
            if segment.observed:
                queue.append(seg_id)
                visited.add(seg_id)
        
        while queue:
            curr_id = queue.popleft()
            curr_segment = self.graph.segments.get(curr_id)
            
            if curr_segment is None:
                continue
            
            # Получаем следующие сегменты
            next_ids = self.graph.get_next_segments(curr_id)
            
            if not next_ids:
                continue
            
            # Исходящий поток из текущего сегмента
            q_out_total = curr_segment.flow
            
            # Распределение по следующим сегментам
            for next_id in next_ids:
                next_segment = self.graph.segments.get(next_id)
                if next_segment is None:
                    continue
                
                # Вероятность поворота
                prob = self.graph.get_turn_probability(curr_id, next_id)
                
                # Входящий поток с учётом затухания
                q_in = q_out_total * prob * Config.DECAY_FACTOR
                
                # Фундаментальная диаграмма следующего сегмента
                fd = FundamentalDiagram(next_segment.road_type, lanes=next_segment.lanes)
                
                # Решение LWR: q = k·u0·(1 - α·k)
                # α·u0·k² - u0·k + q = 0
                # a = α·u0, b = -u0, c = q_in
                
                a = fd.alpha * fd.u0
                b = -fd.u0
                c = q_in
                
                # Дискриминант
                discriminant = b * b - 4 * a * c
                
                if discriminant < 0:
                    # Нет физического решения, используем предельное состояние
                    k_new = fd.kc
                else:
                    # Квадратное уравнение: k = (-b - √D) / (2a)
                    # Выбираем меньший корень (свободная ветвь)
                    sqrt_d = math.sqrt(discriminant)
                    k_new = (-b - sqrt_d) / (2 * a)
                
                # Физические ограничения
                k_new = max(0.0, min(k_new, fd.kj))
                
                # Вычисление скорости и потока
                u_new = fd.speed_from_density(k_new)
                q_new = k_new * u_new
                score = fd.congestion_score(k=k_new)
                
                # Обновление состояния если сегмент ещё не посещён
                if next_id not in visited:
                    next_segment.density = k_new
                    next_segment.speed = u_new
                    next_segment.flow = q_new
                    next_segment.congestion_score = score
                    
                    visited.add(next_id)
                    queue.append(next_id)
                else:
                    # Слияние потоков (если уже посещён)
                    # Усреднение с весом
                    weight = 0.3  # Вес нового потока
                    next_segment.density = (1 - weight) * next_segment.density + weight * k_new
                    next_segment.speed = fd.speed_from_density(next_segment.density)
                    next_segment.flow = next_segment.density * next_segment.speed
                    next_segment.congestion_score = fd.congestion_score(k=next_segment.density)
        
        print(f"Распространение завершено, обработано {len(visited)} сегментов")
    
    def _validate_physical_consistency(self):
        """
        Проверка физической согласованности всех состояний.
        
        Правила:
        1. Никаких отрицательных значений
        2. k ∈ [0, kj], u ∈ [0, u0]
        3. Согласованность u = u(k) в пределах допуска
        """
        warnings = []
        
        for seg_id, segment in self.graph.segments.items():
            fd = FundamentalDiagram(segment.road_type, lanes=segment.lanes)
            
            # Проверка отрицательных значений
            if segment.density < 0:
                segment.density = 0.0
                warnings.append(f"Сегмент {seg_id}: отрицательная плотность исправлена на 0")
            
            if segment.speed < 0:
                segment.speed = 0.0
                warnings.append(f"Сегмент {seg_id}: отрицательная скорость исправлена на 0")
            
            # Ограничение границами
            segment.density = min(segment.density, fd.kj)
            segment.speed = min(segment.speed, fd.u0)
            
            # Проверка согласованности
            u_expected = fd.speed_from_density(segment.density)
            diff = abs(segment.speed - u_expected)
            
            if diff > Config.SPEED_CONSISTENCY_TOL:
                # Корректировка скорости
                segment.speed = u_expected
                warnings.append(
                    f"Сегмент {seg_id}: скорость скорректирована "
                    f"({segment.speed:.1f} → {u_expected:.1f})"
                )
        
        if warnings:
            print(f"Физические проверки: {len(warnings)} предупреждений")
            for w in warnings[:5]:  # Показываем первые 5
                print(f"  - {w}")
    
    def get_results(self) -> List[dict]:
        """Получение результатов в виде списка словарей."""
        if not self.all_states:
            return []
        
        return list(self.all_states.values())
    
    def save_results(self, filepath: str):
        """Сохранение результатов в JSON файл."""
        results = self.get_results()
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        
        print(f"Результаты сохранены в {filepath}")
    
    def get_statistics(self) -> dict:
        """Получение статистики по результатам."""
        if not self.all_states:
            return {}
        
        segments = list(self.all_states.values())
        
        total = len(segments)
        observed = sum(1 for s in segments if s.get('observed', False))
        
        scores = [s.get('score', 1) for s in segments]
        avg_score = sum(scores) / len(scores) if scores else 0
        
        congested = sum(1 for s in scores if s >= 7)
        
        densities = [s.get('density', 0) for s in segments]
        speeds = [s.get('speed', 0) for s in segments]
        flows = [s.get('flow', 0) for s in segments]
        
        return {
            'total_segments': total,
            'observed_segments': observed,
            'observation_ratio': observed / total if total > 0 else 0,
            'average_score': round(avg_score, 2),
            'congested_segments': congested,
            'congested_ratio': round(congested / total, 3) if total > 0 else 0,
            'avg_density': round(sum(densities) / len(densities), 2) if densities else 0,
            'avg_speed': round(sum(speeds) / len(speeds), 2) if speeds else 0,
            'avg_flow': round(sum(flows) / len(flows), 0) if flows else 0,
        }
