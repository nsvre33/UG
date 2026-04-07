"""
Модели данных для транспортной сети.

Содержит классы для представления дорожных сегментов, узлов и графа сети.
"""

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict


@dataclass
class GeoPoint:
    """Географическая точка (широта, долгота)."""
    lat: float
    lon: float
    
    def distance_to(self, other: 'GeoPoint') -> float:
        """
        Вычисление расстояния до другой точки (формула гаверсинусов).
        
        Returns:
            Расстояние в метрах
        """
        R = 6371000  # Радиус Земли в метрах
        
        lat1_rad = math.radians(self.lat)
        lat2_rad = math.radians(other.lat)
        delta_lat = math.radians(other.lat - self.lat)
        delta_lon = math.radians(other.lon - self.lon)
        
        a = (math.sin(delta_lat / 2) ** 2 +
             math.cos(lat1_rad) * math.cos(lat2_rad) *
             math.sin(delta_lon / 2) ** 2)
        
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        
        return R * c
    
    def to_tuple(self) -> Tuple[float, float]:
        return (self.lat, self.lon)


@dataclass
class RoadSegment:
    """
    Дорожный сегмент (участок дороги между узлами).
    
    Attributes:
        segment_id: Уникальный идентификатор сегмента
        name: Название улицы/дороги
        road_type: Тип дороги (motorway, trunk, primary, etc.)
        lanes: Количество полос
        length_m: Длина сегмента в метрах
        from_node: ID начального узла
        to_node: ID конечного узла
        start: Начальная гео-точка
        end: Конечная гео-точка
        direction: Направление (азимут в градусах)
    """
    segment_id: int
    name: str = ""
    road_type: str = "default"
    lanes: int = 1
    length_m: float = 0.0
    from_node: int = 0
    to_node: int = 0
    start: Optional[GeoPoint] = None
    end: Optional[GeoPoint] = None
    direction: float = 0.0
    
    # Состояние трафика (вычисляемое)
    density: float = 0.0      # veh/км
    speed: float = 0.0        # км/ч
    flow: float = 0.0         # veh/ч
    congestion_score: float = 1.0  # 1-10
    
    # Данные наблюдений
    observed: bool = False
    pt_count: int = 0
    pt_median_speed: float = 0.0
    
    @property
    def length_km(self) -> float:
        """Длина сегмента в километрах."""
        return self.length_m / 1000.0
    
    @property
    def capacity_per_lane(self) -> float:
        """Пропускная способность на полосу (veh/ч)."""
        from .fundamental_diagram import FundamentalDiagram
        fd = FundamentalDiagram(self.road_type, lanes=1)
        return fd.qc
    
    @property
    def total_capacity(self) -> float:
        """Общая пропускная способность сегмента (veh/ч)."""
        return self.capacity_per_lane * self.lanes
    
    def get_midpoint(self) -> Optional[GeoPoint]:
        """Получение средней точки сегмента."""
        if self.start is None or self.end is None:
            return None
        
        return GeoPoint(
            lat=(self.start.lat + self.end.lat) / 2,
            lon=(self.start.lon + self.end.lon) / 2
        )
    
    def matches_point(self, point: GeoPoint, threshold_m: float) -> bool:
        """Проверка, находится ли точка в пределах порога от сегмента."""
        midpoint = self.get_midpoint()
        if midpoint is None:
            return False
        
        return midpoint.distance_to(point) <= threshold_m
    
    def to_dict(self) -> dict:
        """Сериализация в словарь."""
        return {
            'segment_id': self.segment_id,
            'segment_name': self.name,
            'density': round(self.density, 2),
            'speed': round(self.speed, 2),
            'flow': round(self.flow, 0),
            'score': round(self.congestion_score, 1),
            'color': self._get_color(),
            'observed': self.observed,
            'pt_count': self.pt_count,
            'pt_median_speed': round(self.pt_median_speed, 1) if self.pt_median_speed > 0 else None,
            'road_type': self.road_type,
            'lanes': self.lanes,
            'length_m': self.length_m,
        }
    
    def _get_color(self) -> str:
        """Получение цвета для визуализации по баллу загруженности."""
        score = self.congestion_score
        
        if score <= 3:
            return "#00CC00"  # Зеленый
        elif score <= 5:
            return "#99CC00"  # Светло-зеленый
        elif score <= 7:
            return "#FFCC00"  # Желтый
        elif score <= 9:
            return "#FF6600"  # Оранжевый
        else:
            return "#CC0000"  # Красный
    
    def reset_state(self):
        """Сброс состояния трафика к фоновому."""
        from .fundamental_diagram import FundamentalDiagram
        fd = FundamentalDiagram(self.road_type, lanes=self.lanes)
        
        # Фоновое состояние: k = 0.12 * kc
        background_k = 0.12 * fd.kc
        self.density = background_k
        self.speed = fd.speed_from_density(background_k)
        self.flow = fd.flow(k=background_k)
        self.congestion_score = fd.congestion_score(k=background_k)
        
        self.observed = False
        self.pt_count = 0
        self.pt_median_speed = 0.0


@dataclass
class Intersection:
    """
    Перекрёсток (узел дорожной сети).
    
    Attributes:
        node_id: Уникальный идентификатор узла
        lat: Широта
        lon: Долгота
        incoming: Список входящих сегментов
        outgoing: Список исходящих сегментов
    """
    node_id: int
    lat: float
    lon: float
    incoming: List[int] = field(default_factory=list)
    outgoing: List[int] = field(default_factory=list)
    
    @property
    def geo_point(self) -> GeoPoint:
        return GeoPoint(lat=self.lat, lon=self.lon)


class TurnMatrix:
    """
    Матрица поворотов на перекрёстке.
    
    Хранит доли потоков β_{ii'} для каждого перехода (вход → выход).
    Формула (2.3): β_{ii'}(t) = q_{ii'}(t) / q_l(t)
    Формула (2.4): Σ_{i'} β_{ii'}(t) = 1
    """
    
    def __init__(self, node_id: int):
        self.node_id = node_id
        # probabilities[in_segment_id][out_segment_id] = probability
        self.probabilities: Dict[int, Dict[int, float]] = defaultdict(dict)
    
    def set_probability(self, in_seg: int, out_seg: int, prob: float):
        """Установка вероятности поворота."""
        self.probabilities[in_seg][out_seg] = prob
    
    def get_probability(self, in_seg: int, out_seg: int) -> float:
        """Получение вероятности поворота."""
        return self.probabilities.get(in_seg, {}).get(out_seg, 0.0)
    
    def get_outgoing_probs(self, in_seg: int) -> Dict[int, float]:
        """Получение всех вероятностей для данного входа."""
        return dict(self.probabilities.get(in_seg, {}))
    
    def validate(self) -> bool:
        """
        Проверка условия сохранения потока (формула 2.4).
        
        Для каждого входа сумма вероятностей должна быть равна 1.
        """
        for in_seg, outs in self.probabilities.items():
            total = sum(outs.values())
            if abs(total - 1.0) > 0.01:  # 1% допуск
                return False
        return True
    
    def normalize(self):
        """Нормализация вероятностей для выполнения условия сохранения."""
        for in_seg in list(self.probabilities.keys()):
            outs = self.probabilities[in_seg]
            total = sum(outs.values())
            if total > 0:
                for out_seg in outs:
                    outs[out_seg] /= total


class TrafficGraph:
    """
    Граф транспортной сети.
    
    Содержит все сегменты, узлы и матрицы поворотов.
    """
    
    def __init__(self):
        self.segments: Dict[int, RoadSegment] = {}
        self.intersections: Dict[int, Intersection] = {}
        self.turn_matrices: Dict[int, TurnMatrix] = {}
        
        # Индексы для быстрого поиска
        self.next_map: Dict[int, List[int]] = defaultdict(list)  # seg_id -> [next_seg_ids]
        self.prev_map: Dict[int, List[int]] = defaultdict(list)  # seg_id -> [prev_seg_ids]
        self.node_to_segments: Dict[int, List[int]] = defaultdict(list)
    
    def add_segment(self, segment: RoadSegment):
        """Добавление сегмента в граф."""
        self.segments[segment.segment_id] = segment
        self.node_to_segments[segment.from_node].append(segment.segment_id)
        self.node_to_segments[segment.to_node].append(segment.segment_id)
    
    def add_intersection(self, intersection: Intersection):
        """Добавление перекрёстка в граф."""
        self.intersections[intersection.node_id] = intersection
        
        # Обновление связей
        for seg_id in intersection.incoming:
            self.prev_map[seg_id].append(intersection.node_id)
        
        for seg_id in intersection.outgoing:
            self.next_map[seg_id].append(intersection.node_id)
    
    def add_turn_matrix(self, matrix: TurnMatrix):
        """Добавление матрицы поворотов."""
        self.turn_matrices[matrix.node_id] = matrix
    
    def get_next_segments(self, seg_id: int) -> List[int]:
        """Получение списка следующих сегментов."""
        segment = self.segments.get(seg_id)
        if segment is None:
            return []
        
        # Следующие сегменты начинаются в том же узле, где заканчивается текущий
        to_node = segment.to_node
        result = []
        
        for other_id, other_seg in self.segments.items():
            if other_id != seg_id and other_seg.from_node == to_node:
                result.append(other_id)
        
        return result
    
    def get_prev_segments(self, seg_id: int) -> List[int]:
        """Получение списка предыдущих сегментов."""
        segment = self.segments.get(seg_id)
        if segment is None:
            return []
        
        # Предыдущие сегменты заканчиваются в том же узле, где начинается текущий
        from_node = segment.from_node
        result = []
        
        for other_id, other_seg in self.segments.items():
            if other_id != seg_id and other_seg.to_node == from_node:
                result.append(other_id)
        
        return result
    
    def get_turn_probability(self, from_seg: int, to_seg: int) -> float:
        """Получение вероятности поворота с одного сегмента на другой."""
        from_segment = self.segments.get(from_seg)
        if from_segment is None:
            return 0.0
        
        # Находим перекрёсток (узел соединения)
        node_id = from_segment.to_node
        
        matrix = self.turn_matrices.get(node_id)
        if matrix is None:
            # Если матрицы нет, предполагаем равномерное распределение
            next_segs = self.get_next_segments(from_seg)
            if len(next_segs) > 0:
                return 1.0 / len(next_segs)
            return 0.0
        
        return matrix.get_probability(from_seg, to_seg)
    
    def match_point_to_segment(self, point: GeoPoint, threshold_m: float) -> Optional[int]:
        """
        Маппинг гео-точки к ближайшему сегменту.
        
        Args:
            point: Гео-точка (например, от транспорта)
            threshold_m: Порог расстояния в метрах
            
        Returns:
            ID ближайшего сегмента или None
        """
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
    
    def get_all_segment_ids(self) -> List[int]:
        """Получение всех ID сегментов."""
        return list(self.segments.keys())
    
    def reset_all_states(self):
        """Сброс состояний всех сегментов к фоновым."""
        for segment in self.segments.values():
            segment.reset_state()
    
    def to_dict(self) -> dict:
        """Сериализация всего графа."""
        return {
            'segments': [seg.to_dict() for seg in self.segments.values()],
            'intersections': [
                {
                    'node_id': i.node_id,
                    'lat': i.lat,
                    'lon': i.lon,
                    'incoming': i.incoming,
                    'outgoing': i.outgoing,
                }
                for i in self.intersections.values()
            ],
        }
