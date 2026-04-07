"""
Математическая модель транспортных потоков для оценки загруженности городской сети.

Пакет содержит:
- config: Конфигурация и константы
- fundamental_diagram: Фундаментальная диаграмма де Ромпа
- models: Модели данных (сегменты, узлы, граф)
- api_parser: Парсер API общественного транспорта
- traffic_model: Основная модель LWR
"""

from .config import Config, VehicleType, RoadType
from .fundamental_diagram import FundamentalDiagram, FDBounds
from .models import TrafficGraph, RoadSegment, Intersection, TurnMatrix, GeoPoint
from .api_parser import PublicTransportAPIParser, TransportObservation
from .traffic_model import TrafficModel

__all__ = [
    # Конфигурация
    'Config',
    'VehicleType', 
    'RoadType',
    
    # Фундаментальная диаграмма
    'FundamentalDiagram',
    'FDBounds',
    
    # Модели данных
    'TrafficGraph',
    'RoadSegment',
    'Intersection',
    'TurnMatrix',
    'GeoPoint',
    
    # API парсер
    'PublicTransportAPIParser',
    'TransportObservation',
    
    # Основная модель
    'TrafficModel',
]

__version__ = '1.0.0'
