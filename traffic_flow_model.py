#!/usr/bin/env python3
"""
Скрипт оценки загруженности транспортных потоков на основе данных общественного транспорта.

Использует математическую модель:
- Фундаментальная диаграмма де Ромпа (u-k-q соотношения)
- LWR модель (закон сохранения: ∂k/∂t + ∂q/∂x = 0)
- Восстановление плотности по скорости через обратную ФД

Работает с API общественного транспорта Екатеринбурга.
"""

import json
import time
import math
import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
from collections import defaultdict

# ============================================
# КОНФИГУРАЦИЯ (изменить при необходимости)
# ============================================

# Параметры сбора данных
API_URL = "https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/php/apiRequest.php"
API_TIMEOUT_SEC = 30
NUM_CYCLES = 3
CYCLE_INTERVAL_SEC = 60  # Интервал между циклами (сек). Для тестирования можно поставить 2

# Фильтрация данных
MIN_SPEED_KMH = 5.0  # Минимальная скорость для учёта ТС (исключаем остановки)
MATCH_THRESHOLD_M = 50.0  # Порог маппинга к сегменту (метры)

# Параметры модели
PT_SHARE_RATIO = 0.05  # Доля ОТ в общем потоке (5%)
DECAY_FACTOR = 0.95  # Затухание при распространении

# Пути к файлам
SEGMENTS_FILE = "data/test_segments.json"
OUTPUT_FILE = "data/results.json"

# Режим работы
MOCK_MODE = True  # Если True, использует тестовые данные вместо реального API

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ============================================
# ФУНДАМЕНТАЛЬНАЯ ДИАГРАММА (де Ромп)
# ============================================

@dataclass
class FDParams:
    """Параметры фундаментальной диаграммы для типа дороги."""
    u0: float = 60.0       # Свободная скорость (км/ч)
    kj_per_lane: float = 45.0  # Плотность затора на полосу (veh/км)
    kc_ratio: float = 0.48     # Отношение kc/kj
    alpha_param: float = 1.05  # Параметр формы свободной ветви
    beta: float = 0.95         # Параметр формы заторной ветви


FD_PARAMS = {
    'motorway':   FDParams(u0=110, kj_per_lane=60, kc_ratio=0.40, alpha_param=1.2,  beta=0.8),
    'trunk':      FDParams(u0=90,  kj_per_lane=55, kc_ratio=0.42, alpha_param=1.15, beta=0.85),
    'primary':    FDParams(u0=70,  kj_per_lane=50, kc_ratio=0.45, alpha_param=1.1,  beta=0.9),
    'secondary':  FDParams(u0=60,  kj_per_lane=45, kc_ratio=0.48, alpha_param=1.05, beta=0.95),
    'tertiary':   FDParams(u0=50,  kj_per_lane=40, kc_ratio=0.50, alpha_param=1.0,  beta=1.0),
    'residential':FDParams(u0=40,  kj_per_lane=35, kc_ratio=0.50, alpha_param=1.0,  beta=1.0),
    'default':    FDParams(u0=60,  kj_per_lane=45, kc_ratio=0.48, alpha_param=1.05, beta=0.95),
}


class FundamentalDiagram:
    """
    Фундаментальная диаграмма де Ромпа.
    
    Связывает плотность k, скорость u и поток q:
    - q = k·u (базовое соотношение)
    - u(k) = u0·(1 - α·k) при k ≤ kc (свободная ветвь)
    - u(k) = γ·(1/k - 1/kj)^β при k > kc (заторная ветвь)
    """
    
    def __init__(self, road_type: str = 'default', lanes: int = 1):
        params = FD_PARAMS.get(road_type, FD_PARAMS['default'])
        
        self.road_type = road_type
        self.lanes = lanes
        
        # Базовые параметры
        self.u0 = params.u0
        self.kj_per_lane = params.kj_per_lane
        self.kj = params.kj_per_lane * lanes
        self.kc_ratio = params.kc_ratio
        self.alpha_param = params.alpha_param
        self.beta = params.beta
        
        # Вычисляемые параметры
        self.kc = self.kc_ratio * self.kj
        self.alpha = self.alpha_param / self.kj
        self.uc = self.u0 * (1 - self.alpha * self.kc)
        self.gamma = self._compute_gamma()
        self.qc = self.kc * self.uc
    
    def _compute_gamma(self) -> float:
        """Вычисление параметра γ для непрерывности."""
        numerator = self.u0 * (1 - self.alpha * self.kc)
        denominator = (1.0 / self.kc - 1.0 / self.kj) ** self.beta
        if denominator <= 0:
            return self.u0 * self.kc
        return numerator / denominator
    
    def speed_from_density(self, k: float) -> float:
        """Вычисление скорости по плотности (формула 3.6)."""
        k = max(0.0, min(k, self.kj))
        
        if k <= 0:
            return self.u0
        if k >= self.kj:
            return 0.0
        
        if k <= self.kc:
            u = self.u0 * (1 - self.alpha * k)
        else:
            term = (1.0 / k - 1.0 / self.kj)
            if term <= 0:
                return 0.0
            u = self.gamma * (term ** self.beta)
        
        return max(0.0, min(self.u0, u))
    
    def density_from_speed(self, u: float) -> float:
        """Вычисление плотности по скорости (формула 3.8)."""
        u = max(0.0, min(u, self.u0))
        
        if u >= self.u0:
            return 0.0
        if u <= 0:
            return self.kj
        
        if u >= self.uc:
            # Свободная ветвь (обращение)
            k = (1 - u / self.u0) / self.alpha
        else:
            # Заторная ветвь (обращение)
            if self.gamma <= 0:
                return self.kc
            ratio = u / self.gamma
            if ratio <= 0:
                return self.kj
            power = 1.0 / self.beta
            term = ratio ** power
            k = 1.0 / (term + 1.0 / self.kj)
        
        return max(0.0, min(self.kj, k))
    
    def flow(self, k: Optional[float] = None, u: Optional[float] = None) -> float:
        """Вычисление потока q = k·u."""
        if k is not None and u is not None:
            k = max(0.0, min(k, self.kj))
            u = max(0.0, min(u, self.u0))
            return k * u
        elif k is not None:
            k = max(0.0, min(k, self.kj))
            u = self.speed_from_density(k)
            return k * u
        elif u is not None:
            u = max(0.0, min(u, self.u0))
            k = self.density_from_speed(u)
            return k * u
        return 0.0
    
    def congestion_score(self, k: Optional[float] = None, u: Optional[float] = None) -> float:
        """Вычисление балла загруженности (1-10)."""
        if k is None and u is not None:
            k = self.density_from_speed(u)
        elif k is None:
            return 1.0
        
        k = max(0.0, min(k, self.kj))
        ratio = k / self.kj
        score = 1 + 9 * (ratio ** 1.5)
        return max(1.0, min(10.0, score))


# ============================================
# МОДЕЛИ ДАННЫХ
# ============================================

@dataclass
class GeoPoint:
    """Географическая точка."""
    lat: float
    lon: float
    
    def distance_to(self, other: 'GeoPoint') -> float:
        """Расстояние между точками (формула гаверсинусов)."""
        R = 6371000  # м
        lat1_rad = math.radians(self.lat)
        lat2_rad = math.radians(other.lat)
        delta_lat = math.radians(other.lat - self.lat)
        delta_lon = math.radians(other.lon - self.lon)
        
        a = (math.sin(delta_lat / 2) ** 2 +
             math.cos(lat1_rad) * math.cos(lat2_rad) *
             math.sin(delta_lon / 2) ** 2)
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return R * c


@dataclass
class RoadSegment:
    """Дорожный сегмент."""
    segment_id: int
    name: str = ""
    road_type: str = "default"
    lanes: int = 1
    length_m: float = 100.0
    from_node: int = 0
    to_node: int = 0
    start: Optional[GeoPoint] = None
    end: Optional[GeoPoint] = None
    
    # Состояние трафика
    density: float = 0.0
    speed: float = 0.0
    flow: float = 0.0
    congestion_score: float = 1.0
    observed: bool = False
    vehicle_count: int = 0
    avg_speed: float = 0.0
    
    @property
    def length_km(self) -> float:
        return self.length_m / 1000.0
    
    def get_midpoint(self) -> Optional[GeoPoint]:
        if self.start is None or self.end is None:
            return None
        return GeoPoint(
            lat=(self.start.lat + self.end.lat) / 2,
            lon=(self.start.lon + self.end.lon) / 2
        )
    
    def to_dict(self) -> dict:
        return {
            'segment_id': self.segment_id,
            'segment_name': self.name,
            'vehicle_count': self.vehicle_count,
            'avg_speed_kmh': round(self.avg_speed, 1),
            'density_veh_km': round(self.density, 1),
            'flow_veh_h': round(self.flow, 0),
            'congestion_level': self._get_congestion_level(),
            'score': round(self.congestion_score, 1),
            'observed': self.observed,
        }
    
    def _get_congestion_level(self) -> str:
        score = self.congestion_score
        if score <= 3:
            return "free"
        elif score <= 5:
            return "light"
        elif score <= 7:
            return "medium"
        elif score <= 9:
            return "heavy"
        else:
            return "jam"


@dataclass
class VehicleObservation:
    """Наблюдение транспортного средства."""
    gos_num: str
    lat: float
    lon: float
    speed: float
    timestamp: float
    rtype: str  # А, Тб, Тм
    route: str = ""
    
    @property
    def is_public(self) -> bool:
        return self.rtype in ('А', 'Тб', 'Тм')
    
    @property
    def is_moving(self) -> bool:
        return self.speed >= MIN_SPEED_KMH


# ============================================
# API ПАРСЕР
# ============================================

class PublicTransportAPIParser:
    """Парсер API общественного транспорта Екатеринбурга."""
    
    DEFAULT_ROUTE_IDS = [
        1, 5, 11, 90, 117, 134, 152, 180, 185, 189, 192, 197, 203, 205, 222, 234,
        241, 254, 264, 292, 297, 301, 311, 320, 324, 368, 382, 391, 395, 398, 404,
    ]
    
    def __init__(self, mock_mode: bool = True):
        self.mock_mode = mock_mode
        self.route_ids = self.DEFAULT_ROUTE_IDS
        self.session_id = f"{int(time.time())}_{hash(str(time.time())) % 10000:04d}"
    
    def fetch_api(self) -> List[VehicleObservation]:
        """
        Единичный запрос к API.
        
        Returns:
            Список наблюдений
        """
        if self.mock_mode:
            return self._generate_mock_data()
        
        try:
            return self._fetch_real_api()
        except Exception as e:
            logger.error(f"Ошибка API: {e}")
            return []
    
    def _fetch_real_api(self) -> List[VehicleObservation]:
        """Реальный HTTP-запрос к API."""
        import urllib.request
        import urllib.error
        
        headers = {
            "Content-Type": "text/plain;charset=UTF-8",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/",
        }
        
        request_data = {
            "t": self.session_id,
            "ct": 26,
            "cd": "getVehiclesAnimation.php",
            "reg": 66002,
            "data": {
                "wuid": 123456789012,
                "rids": ",".join(map(str, self.route_ids)),
                "curk": 0
            }
        }
        
        body = json.dumps(request_data, ensure_ascii=False).encode('utf-8')
        
        req = urllib.request.Request(
            API_URL,
            data=body,
            headers=headers,
            method='POST'
        )
        
        with urllib.request.urlopen(req, timeout=API_TIMEOUT_SEC) as response:
            raw_data = response.read().decode('utf-8')
            data = json.loads(raw_data)
            return self._parse_response(data)
    
    def _parse_response(self, data: Dict[str, Any]) -> List[VehicleObservation]:
        """Парсинг ответа API."""
        observations = []
        
        anims = []
        if isinstance(data, dict):
            if 'data' in data and isinstance(data['data'], dict):
                anims = data['data'].get('anims', [])
            elif 'anims' in data:
                anims = data.get('anims', [])
        elif isinstance(data, list):
            anims = data
        
        for item in anims:
            try:
                nav_time_str = item.get('navTime', '')
                timestamp = time.time()
                if nav_time_str:
                    try:
                        dt = datetime.fromisoformat(nav_time_str.replace('Z', '+00:00'))
                        timestamp = dt.timestamp()
                    except (ValueError, TypeError):
                        pass
                
                obs = VehicleObservation(
                    gos_num=str(item.get('gosNum', '')),
                    lat=float(item.get('lat', 0)),
                    lon=float(item.get('lng', 0)),
                    speed=float(item.get('speed', 0)),
                    timestamp=timestamp,
                    rtype=item.get('rtype', ''),
                    route=str(item.get('rnum', ''))
                )
                
                if obs.is_public:
                    observations.append(obs)
                    
            except (ValueError, TypeError):
                continue
        
        return observations
    
    def _generate_mock_data(self, num_vehicles: int = 50) -> List[VehicleObservation]:
        """Генерация тестовых данных с привязкой к сегментам."""
        import random
        
        observations = []
        
        # Координаты тестовой сети (центр Екатеринбурга)
        base_lat = 56.8389
        base_lon = 60.6057
        step = 0.005  # ~500 метров
        
        rtypes = ['А', 'Тб', 'Тм']
        routes = ['01', '05', '13', '24', '32', '40', '57', '61', '77', '88']
        
        # Генерируем ТС на сегментах тестовой сети
        for i in range(num_vehicles):
            # Выбираем случайный сегмент из тестовой сетки 3x3
            row = random.randint(0, 2)
            col = random.randint(0, 2)
            
            lat = base_lat + row * step
            lon = base_lon + col * step
            
            # Добавляем небольшое смещение вдоль сегмента
            offset = random.uniform(-0.002, 0.002)
            if random.random() < 0.5:
                lon += offset  # Горизонтальный сегмент
            else:
                lat += offset  # Вертикальный сегмент
            
            # Скорость: 10% остановившиеся, 30% медленные, 60% нормальные
            if random.random() < 0.1:
                speed = random.uniform(0, 5)
            elif random.random() < 0.3:
                speed = random.uniform(5, 25)
            else:
                speed = random.uniform(25, 55)
            
            obs = VehicleObservation(
                gos_num=f"ГОС{i:04d}",
                lat=lat,
                lon=lon,
                speed=speed,
                timestamp=time.time(),
                rtype=random.choice(rtypes),
                route=random.choice(routes)
            )
            
            if obs.is_public:
                observations.append(obs)
        
        return observations
    
    def collect_cycles(self) -> List[List[VehicleObservation]]:
        """
        Сбор данных в NUM_CYCLES циклов с интервалом CYCLE_INTERVAL_SEC.
        
        Returns:
            Список циклов, каждый — список наблюдений
        """
        all_cycles = []
        
        for cycle in range(1, NUM_CYCLES + 1):
            logger.info(f"Цикл сбора {cycle}/{NUM_CYCLES}...")
            
            data = self.fetch_api()
            all_cycles.append(data)
            
            logger.info(f"  Получено {len(data)} наблюдений")
            
            if cycle < NUM_CYCLES:
                logger.info(f"  Ожидание {CYCLE_INTERVAL_SEC} сек...")
                time.sleep(CYCLE_INTERVAL_SEC)
        
        return all_cycles


# ============================================
# МАППИНГ И АГРЕГАЦИЯ
# ============================================

class SegmentMapper:
    """Маппинг наблюдений к сегментам."""
    
    def __init__(self, segments: List[RoadSegment]):
        self.segments = {seg.segment_id: seg for seg in segments}
    
    def match_point(self, point: GeoPoint, threshold_m: float) -> Optional[int]:
        """Нахождение ближайшего сегмента."""
        best_seg_id = None
        best_distance = threshold_m
        
        for seg_id, segment in self.segments.items():
            midpoint = segment.get_midpoint()
            if midpoint is None:
                continue
            
            dist = midpoint.distance_to(point)
            if dist < best_distance:
                best_distance = dist
                best_seg_id = seg_id
        
        return best_seg_id
    
    def aggregate_observations(
        self, 
        cycles: List[List[VehicleObservation]]
    ) -> Dict[int, Dict[str, Any]]:
        """
        Агрегация наблюдений по сегментам.
        
        Для каждого сегмента:
        - Уникальные ТС (по gosNum)
        - Средняя скорость движущихся ТС
        - Количество наблюдений
        
        Returns:
            Dict[seg_id, {unique_vehicles, speeds, count}]
        """
        # Все наблюдения за все циклы
        all_observations = []
        for cycle in cycles:
            all_observations.extend(cycle)
        
        # Группировка по gosNum для исключения неподвижных
        vehicle_history: Dict[str, List[float]] = defaultdict(list)
        for obs in all_observations:
            vehicle_history[obs.gos_num].append(obs.speed)
        
        # Исключение ТС, которые были неподвижны во всех циклах
        moving_vehicles = set()
        for gos_num, speeds in vehicle_history.items():
            # Если хотя бы одно измерение показывает движение
            if any(s >= MIN_SPEED_KMH for s in speeds):
                moving_vehicles.add(gos_num)
        
        # Агрегация по сегментам
        segment_data: Dict[int, Dict[str, Any]] = {}
        
        for obs in all_observations:
            # Пропускаем неподвижные ТС
            if obs.gos_num not in moving_vehicles:
                continue
            
            # Пропускаем текущее наблюдение если скорость < MIN_SPEED_KMH
            if obs.speed < MIN_SPEED_KMH:
                continue
            
            # Маппинг к сегменту
            point = GeoPoint(lat=obs.lat, lon=obs.lon)
            seg_id = self.match_point(point, MATCH_THRESHOLD_M)
            
            if seg_id is not None:
                if seg_id not in segment_data:
                    segment_data[seg_id] = {
                        'unique_vehicles': set(),
                        'speeds': [],
                        'count': 0
                    }
                
                segment_data[seg_id]['unique_vehicles'].add(obs.gos_num)
                segment_data[seg_id]['speeds'].append(obs.speed)
                segment_data[seg_id]['count'] += 1
        
        return segment_data


# ============================================
# МАТЕМАТИЧЕСКАЯ МОДЕЛЬ
# ============================================

class TrafficModel:
    """
    Макроскопическая модель транспортных потоков.
    
    Реализует:
    - Закон сохранения: ∂k/∂t + ∂q/∂x = 0
    - Фундаментальную диаграмму де Ромпа
    - Распространение по графу
    """
    
    def __init__(self, segments: List[RoadSegment]):
        self.segments = {seg.segment_id: seg for seg in segments}
        self.mapper = SegmentMapper(segments)
    
    def apply_fundamental_diagram(
        self, 
        segment_data: Dict[int, Dict[str, Any]]
    ) -> Dict[int, Dict[str, Any]]:
        """
        Применение фундаментальной диаграммы для оценки состояния.
        
        Для каждого наблюдаемого сегмента:
        1. Вычисляется средняя скорость ОТ
        2. По обратной ФД восстанавливается плотность k(u)
        3. Пересчитывается на общий поток (ОТ → все ТС)
        4. Гарантируется: k > 0, u > 0, q > 0
        
        Returns:
            Dict[seg_id, {density, speed, flow, score, ...}]
        """
        results = {}
        
        for seg_id, data in segment_data.items():
            segment = self.segments.get(seg_id)
            if segment is None:
                continue
            
            speeds = data['speeds']
            if not speeds:
                continue
            
            # Средняя скорость (медиана для устойчивости)
            avg_speed = sorted(speeds)[len(speeds) // 2]
            
            # Фундаментальная диаграмма для этого типа дороги
            fd = FundamentalDiagram(segment.road_type, lanes=segment.lanes)
            
            # Плотность из скорости (обратная ФД)
            k_pt = fd.density_from_speed(avg_speed)
            
            # Пересчёт на общий поток (ОТ → все ТС)
            # k_total = k_pt / PT_SHARE_RATIO
            k_total = k_pt / PT_SHARE_RATIO
            
            # Регуляризация: ограничение максимальной плотности
            k_total = min(k_total, fd.kj)
            
            # Гарантия положительности
            k_total = max(0.1, k_total)
            
            # Скорость из плотности (прямая ФД)
            u = fd.speed_from_density(k_total)
            u = max(0.1, u)  # Гарантия положительности
            
            # Поток
            q = k_total * u
            q = max(0.1, q)  # Гарантия положительности
            
            # Балл загруженности
            score = fd.congestion_score(k=k_total)
            
            # Нормализация скорости для балльной оценки
            speed_norm = min(avg_speed / fd.u0, 1.0)
            
            # Итоговый score с учётом количества ТС и полос
            lanes_weight = segment.lanes
            final_score = len(data['unique_vehicles']) * speed_norm * lanes_weight
            
            results[seg_id] = {
                'vehicle_count': len(data['unique_vehicles']),
                'avg_speed': avg_speed,
                'density': k_total,
                'speed': u,
                'flow': q,
                'score': score,
                'final_score': final_score,
                'pt_count': data['count'],
            }
        
        return results
    
    def propagate_conservation(self, states: Dict[int, Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
        """
        Применение закона сохранения в узлах для согласования соседних сегментов.
        
        Формула (2.3)-(2.4):
        - β_ii' = q_ll' / q_l (распределение в узлах)
        - Σβ_ii' = 1 (сохранение ТС)
        
        Распространяет состояния от наблюдаемых сегментов к соседним.
        """
        # Копия состояний
        all_states = dict(states)
        
        # Очередь для распространения
        queue = list(states.keys())
        visited = set(states.keys())
        
        while queue:
            curr_id = queue.pop(0)
            curr_state = all_states.get(curr_id)
            
            if curr_state is None:
                continue
            
            curr_segment = self.segments.get(curr_id)
            if curr_segment is None:
                continue
            
            # Находим следующие сегменты
            next_ids = self._get_next_segments(curr_id)
            
            if not next_ids:
                continue
            
            # Исходящий поток
            q_out = curr_state['flow']
            
            # Распределение по следующим сегментам
            for next_id in next_ids:
                next_segment = self.segments.get(next_id)
                if next_segment is None:
                    continue
                
                # Вероятность поворота (равномерное распределение)
                prob = 1.0 / len(next_ids)
                
                # Входящий поток с затуханием
                q_in = q_out * prob * DECAY_FACTOR
                
                # Фундаментальная диаграмма следующего сегмента
                fd = FundamentalDiagram(next_segment.road_type, lanes=next_segment.lanes)
                
                # Решение для новой плотности (LWR)
                # q = k·u0·(1 - α·k) → квадратное уравнение
                a = fd.alpha * fd.u0
                b = -fd.u0
                c = q_in
                
                discriminant = b * b - 4 * a * c
                
                if discriminant < 0:
                    k_new = fd.kc
                else:
                    sqrt_d = math.sqrt(discriminant)
                    k_new = (-b - sqrt_d) / (2 * a)
                
                # Ограничения
                k_new = max(0.1, min(k_new, fd.kj))
                u_new = fd.speed_from_density(k_new)
                u_new = max(0.1, u_new)
                q_new = k_new * u_new
                q_new = max(0.1, q_new)
                score = fd.congestion_score(k=k_new)
                
                # Обновление если ещё не посещён
                if next_id not in visited:
                    all_states[next_id] = {
                        'vehicle_count': 0,
                        'avg_speed': u_new,
                        'density': k_new,
                        'speed': u_new,
                        'flow': q_new,
                        'score': score,
                        'final_score': 0,
                        'pt_count': 0,
                        'propagated': True,
                    }
                    visited.add(next_id)
                    queue.append(next_id)
        
        return all_states
    
    def _get_next_segments(self, seg_id: int) -> List[int]:
        """Получение следующих сегментов."""
        segment = self.segments.get(seg_id)
        if segment is None:
            return []
        
        to_node = segment.to_node
        result = []
        
        for other_id, other_seg in self.segments.items():
            if other_id != seg_id and other_seg.from_node == to_node:
                result.append(other_id)
        
        return result
    
    def run_simulation(
        self, 
        cycles: List[List[VehicleObservation]]
    ) -> Dict[int, Dict[str, Any]]:
        """
        Запуск полной симуляции.
        
        1. Агрегация наблюдений по сегментам
        2. Применение фундаментальной диаграммы
        3. Распространение по графу (LWR)
        
        Returns:
            Dict[seg_id, состояние]
        """
        # Шаг 1: Агрегация
        logger.info("Агрегация наблюдений по сегментам...")
        segment_data = self.mapper.aggregate_observations(cycles)
        logger.info(f"  Найдено {len(segment_data)} наблюдаемых сегментов")
        
        # Шаг 2: Применение ФД
        logger.info("Применение фундаментальной диаграммы...")
        observed_states = self.apply_fundamental_diagram(segment_data)
        
        # Шаг 3: Распространение
        logger.info("Распространение по графу (LWR)...")
        all_states = self.propagate_conservation(observed_states)
        
        # Обновление объектов сегментов
        for seg_id, state in all_states.items():
            segment = self.segments.get(seg_id)
            if segment is None:
                continue
            
            segment.density = state['density']
            segment.speed = state['speed']
            segment.flow = state['flow']
            segment.congestion_score = state['score']
            segment.observed = seg_id in observed_states
            segment.vehicle_count = state.get('vehicle_count', 0)
            segment.avg_speed = state.get('avg_speed', 0)
        
        return all_states


# ============================================
# ЗАГРУЗКА СЕГМЕНТОВ
# ============================================

def load_segments(filepath: str) -> List[RoadSegment]:
    """Загрузка сегментов из JSON файла."""
    with open(filepath, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    segments = []
    for item in data:
        segment = RoadSegment(
            segment_id=int(item.get('segment_id', item.get('id', 0))),
            name=item.get('name', item.get('street', f"Сегмент {item.get('segment_id', 0)}")),
            road_type=item.get('road_type', item.get('type', 'default')),
            lanes=int(item.get('lanes', item.get('num_lanes', 1))),
            length_m=float(item.get('length_m', item.get('length', 100))),
            from_node=int(item.get('from_node', item.get('start_node', 0))),
            to_node=int(item.get('to_node', item.get('end_node', 0))),
        )
        
        if 'start_lat' in item and 'start_lon' in item:
            segment.start = GeoPoint(
                lat=float(item['start_lat']),
                lon=float(item['start_lon'])
            )
        if 'end_lat' in item and 'end_lon' in item:
            segment.end = GeoPoint(
                lat=float(item['end_lat']),
                lon=float(item['end_lon'])
            )
        
        segments.append(segment)
    
    logger.info(f"Загружено {len(segments)} сегментов")
    return segments


def create_test_segments() -> List[RoadSegment]:
    """Создание тестовой сети сегментов."""
    segments = []
    
    base_lat = 56.8389
    base_lon = 60.6057
    step = 0.005
    
    road_types = ['primary', 'secondary', 'tertiary']
    
    seg_id = 1
    for i in range(3):
        lat = base_lat + i * step
        rtype = road_types[i % len(road_types)]
        
        for j in range(2):
            lon_start = base_lon + j * step
            lon_end = base_lon + (j + 1) * step
            
            segment = RoadSegment(
                segment_id=seg_id,
                name=f"Улица {i+1}-{j+1}",
                road_type=rtype,
                lanes=2 if rtype == 'primary' else 1,
                length_m=500,
                from_node=i * 3 + j + 1,
                to_node=i * 3 + j + 2,
                start=GeoPoint(lat=lat, lon=lon_start),
                end=GeoPoint(lat=lat, lon=lon_end),
            )
            segments.append(segment)
            seg_id += 1
    
    for j in range(3):
        lon = base_lon + j * step
        rtype = road_types[j % len(road_types)]
        
        for i in range(2):
            lat_start = base_lat + i * step
            lat_end = base_lat + (i + 1) * step
            
            segment = RoadSegment(
                segment_id=seg_id,
                name=f"Проспект {j+1}-{i+1}",
                road_type=rtype,
                lanes=2 if rtype == 'primary' else 1,
                length_m=500,
                from_node=i * 3 + j + 1,
                to_node=(i + 1) * 3 + j + 1,
                start=GeoPoint(lat=lat_start, lon=lon),
                end=GeoPoint(lat=lat_end, lon=lon),
            )
            segments.append(segment)
            seg_id += 1
    
    logger.info(f"Создано {len(segments)} тестовых сегментов")
    return segments


# ============================================
# ОСНОВНАЯ ФУНКЦИЯ
# ============================================

def run_simulation():
    """
    Основная функция запуска симуляции.
    
    1. Загружает/создаёт дорожную сеть
    2. Собирает данные API в 3 цикла
    3. Применяет математическую модель
    4. Выводит результаты
    """
    logger.info("=" * 60)
    logger.info("СИСТЕМА ОЦЕНКИ ЗАГРУЖЕННОСТИ ТРАНСПОРТНЫХ ПОТОКОВ")
    logger.info("=" * 60)
    
    # Шаг 1: Загрузка сети
    logger.info("\nШАГ 1: ЗАГРУЗКА ДОРОЖНОЙ СЕТИ")
    
    import os
    os.makedirs('data', exist_ok=True)
    
    if os.path.exists(SEGMENTS_FILE):
        segments = load_segments(SEGMENTS_FILE)
    else:
        logger.info(f"Файл {SEGMENTS_FILE} не найден, создаю тестовую сеть...")
        segments = create_test_segments()
        
        # Сохранение тестовых сегментов
        test_data = []
        for seg in segments:
            item = {
                'segment_id': seg.segment_id,
                'name': seg.name,
                'road_type': seg.road_type,
                'lanes': seg.lanes,
                'length_m': seg.length_m,
                'from_node': seg.from_node,
                'to_node': seg.to_node,
            }
            if seg.start:
                item['start_lat'] = seg.start.lat
                item['start_lon'] = seg.start.lon
            if seg.end:
                item['end_lat'] = seg.end.lat
                item['end_lon'] = seg.end.lon
            test_data.append(item)
        
        with open(SEGMENTS_FILE, 'w', encoding='utf-8') as f:
            json.dump(test_data, f, ensure_ascii=False, indent=2)
        logger.info(f"Тестовые сегменты сохранены в {SEGMENTS_FILE}")
    
    # Шаг 2: Сбор данных API
    logger.info("\nШАГ 2: СБОР ДАННЫХ ОБЩЕСТВЕННОГО ТРАНСПОРТА")
    logger.info(f"Режим: {'TEST (mock)' if MOCK_MODE else 'REAL API'}")
    logger.info(f"Количество циклов: {NUM_CYCLES}, интервал: {CYCLE_INTERVAL_SEC} сек")
    
    parser = PublicTransportAPIParser(mock_mode=MOCK_MODE)
    cycles = parser.collect_cycles()
    
    total_observations = sum(len(c) for c in cycles)
    logger.info(f"Всего получено {total_observations} наблюдений")
    
    # Шаг 3: Запуск модели
    logger.info("\nШАГ 3: ПРИМЕНЕНИЕ МАТЕМАТИЧЕСКОЙ МОДЕЛИ")
    
    model = TrafficModel(segments)
    states = model.run_simulation(cycles)
    
    # Шаг 4: Формирование результатов
    logger.info("\nШАГ 4: ФОРМИРОВАНИЕ РЕЗУЛЬТАТОВ")
    
    results = {
        'timestamp': datetime.now().isoformat(),
        'num_cycles': NUM_CYCLES,
        'cycle_interval_sec': CYCLE_INTERVAL_SEC,
        'mock_mode': MOCK_MODE,
        'total_observations': total_observations,
        'segments': []
    }
    
    for seg in segments:
        state = states.get(seg.segment_id, {})
        
        seg_result = {
            'segment_id': seg.segment_id,
            'segment_name': seg.name,
            'vehicle_count': state.get('vehicle_count', 0),
            'avg_speed_kmh': round(state.get('avg_speed', 0), 1),
            'density_veh_km': round(state.get('density', 0), 1),
            'flow_veh_h': round(state.get('flow', 0), 0),
            'congestion_level': seg._get_congestion_level(),
            'score': round(state.get('score', 1), 1),
            'observed': seg.observed,
        }
        results['segments'].append(seg_result)
    
    # Статистика
    observed_count = sum(1 for s in results['segments'] if s['observed'])
    avg_score = sum(s['score'] for s in results['segments']) / len(results['segments']) if results['segments'] else 0
    congested_count = sum(1 for s in results['segments'] if s['score'] >= 7)
    
    results['statistics'] = {
        'total_segments': len(segments),
        'observed_segments': observed_count,
        'average_score': round(avg_score, 2),
        'congested_segments': congested_count,
    }
    
    # Вывод результатов
    logger.info("\n" + "=" * 60)
    logger.info("РЕЗУЛЬТАТЫ")
    logger.info("=" * 60)
    
    logger.info(f"\nСтатистика:")
    logger.info(f"  Всего сегментов: {results['statistics']['total_segments']}")
    logger.info(f"  Наблюдаемых сегментов: {results['statistics']['observed_segments']}")
    logger.info(f"  Средний балл: {results['statistics']['average_score']:.2f}")
    logger.info(f"  Загруженных (score ≥ 7): {results['statistics']['congested_segments']}")
    
    logger.info("\nДетали по сегментам:")
    for seg in results['segments'][:10]:  # Первые 10
        status = "НАБЛЮДАЕМЫЙ" if seg['observed'] else "РАСЧЁТНЫЙ"
        logger.info(f"  Сегмент {seg['segment_id']}: {seg['segment_name']}")
        logger.info(f"    ТС: {seg['vehicle_count']}, скорость: {seg['avg_speed_kmh']} км/ч")
        logger.info(f"    Плотность: {seg['density_veh_km']} veh/км, поток: {seg['flow_veh_h']} veh/ч")
        logger.info(f"    Балл: {seg['score']} ({seg['congestion_level']}, {status})")
    
    # Сохранение результатов
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    
    logger.info(f"\nРезультаты сохранены в {OUTPUT_FILE}")
    logger.info("\n" + "=" * 60)
    logger.info("СИМУЛЯЦИЯ ЗАВЕРШЕНА УСПЕШНО")
    logger.info("=" * 60)
    
    return results


if __name__ == '__main__':
    run_simulation()
