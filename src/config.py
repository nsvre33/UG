"""
Конфигурация и константы для математической модели транспортных потоков.
"""

from enum import IntEnum


class Config:
    """Конфигурационные параметры модели."""
    
    # Параметры сбора данных
    COLLECTION_INTERVAL_SEC = 30
    NUM_CYCLES = 3
    
    # Фильтрация данных
    MIN_VALID_SPEED_KMH = 5.0  # Минимальная валидная скорость (отбрасываем остановки)
    MATCH_THRESHOLD_M = 50.0   # Порог маппинга к сегменту (метры)
    
    # Параметры модели
    PT_SHARE_RATIO = 0.05      # Доля общественного транспорта в общем потоке (5%)
    DECAY_FACTOR = 0.95        # Коэффициент затухания при распространении
    
    # Физические ограничения
    MAX_DENSITY_RATIO = 1.0    # Максимальное отношение плотности к kj
    SPEED_CONSISTENCY_TOL = 5.0  # Допуск проверки согласованности скорости (км/ч)
    
    # API параметры (ЕКТЦ Екатеринбург)
    API_BASE_URL = "https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/php/apiRequest.php"
    API_TIMEOUT_SEC = 30
    API_CONTENT_TYPE = 26
    API_REGION_ID = 66002


class VehicleType(IntEnum):
    """Типы транспортных средств."""
    CAR = 1
    BUS = 2
    TROLLEY = 3
    TRAM = 4
    
    @classmethod
    def is_public(cls, rtype: str) -> bool:
        """Проверка, является ли тип общественным транспортом."""
        return rtype in ('А', 'Тб', 'Тм')
    
    @classmethod
    def from_rtype(cls, rtype: str) -> int:
        """Преобразование типа из API в код."""
        mapping = {
            'А': cls.BUS,
            'Тб': cls.TROLLEY,
            'Тм': cls.TRAM,
        }
        return mapping.get(rtype, cls.CAR)


# Константа для общественных типов транспорта
VEHICLE_PUBLIC_TYPES = (VehicleType.BUS, VehicleType.TROLLEY, VehicleType.TRAM)


class RoadType:
    """Параметры фундаментальной диаграммы для типов дорог."""
    
    # Формат: (u0, kj_per_lane, kc_ratio, alpha, beta)
    # u0: свободная скорость (км/ч)
    # kj_per_lane: плотность затора на полосу (veh/км)
    # kc_ratio: отношение критической плотности к kj
    # alpha: параметр свободной ветви
    # beta: параметр заторной ветви
    
    PARAMETERS = {
        'motorway':   {'u0': 110, 'kj_per_lane': 60, 'kc_ratio': 0.40, 'alpha': 1.2,  'beta': 0.8},
        'trunk':      {'u0': 90,  'kj_per_lane': 55, 'kc_ratio': 0.42, 'alpha': 1.15, 'beta': 0.85},
        'primary':    {'u0': 70,  'kj_per_lane': 50, 'kc_ratio': 0.45, 'alpha': 1.1,  'beta': 0.9},
        'secondary':  {'u0': 60,  'kj_per_lane': 45, 'kc_ratio': 0.48, 'alpha': 1.05, 'beta': 0.95},
        'tertiary':   {'u0': 50,  'kj_per_lane': 40, 'kc_ratio': 0.50, 'alpha': 1.0,  'beta': 1.0},
        'residential':{'u0': 40,  'kj_per_lane': 35, 'kc_ratio': 0.50, 'alpha': 1.0,  'beta': 1.0},
        'default':    {'u0': 60,  'kj_per_lane': 45, 'kc_ratio': 0.48, 'alpha': 1.05, 'beta': 0.95},
    }
    
    @classmethod
    def get_params(cls, road_type: str) -> dict:
        """Получение параметров для типа дороги."""
        return cls.PARAMETERS.get(road_type, cls.PARAMETERS['default'])
    
    @classmethod
    def get_all_types(cls) -> list:
        """Список всех типов дорог."""
        return list(cls.PARAMETERS.keys())
