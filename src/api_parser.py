"""
Парсер API общественного транспорта Екатеринбурга.

Сбор данных о местоположении и скорости транспортных средств.
API: https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/php/apiRequest.php
"""

import json
import time
import random
import urllib.request
import urllib.error
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from datetime import datetime

from .config import Config, VehicleType


@dataclass
class TransportObservation:
    """Наблюдение транспортного средства."""
    device_code: str
    lat: float
    lon: float
    speed: float  # км/ч
    timestamp: float  # Unix timestamp
    rtype: str  # Тип: А, Тб, Тм
    route: str = ""
    rid: int = 0  # ID маршрута
    srid: int = 0  # ID сегмента маршрута
    
    @property
    def vehicle_type(self) -> int:
        return VehicleType.from_rtype(self.rtype)
    
    @property
    def is_public(self) -> bool:
        return VehicleType.is_public(self.rtype)
    
    def to_dict(self) -> dict:
        return {
            'device_code': self.device_code,
            'lat': self.lat,
            'lon': self.lon,
            'speed': self.speed,
            'timestamp': self.timestamp,
            'rtype': self.rtype,
            'route': self.route,
            'rid': self.rid,
            'srid': self.srid,
        }


class PublicTransportAPIParser:
    """
    Парсер API общественного транспорта Екатеринбурга.
    
    Реализует сбор данных в 3 цикла по 30 секунд.
    Формат запроса соответствует API ЕКТЦ.
    """
    
    # Маршруты для мониторинга (из примера curl)
    DEFAULT_ROUTE_IDS = [
        1, 5, 11, 90, 117, 134, 152, 180, 185, 189, 192, 197, 203, 205, 222, 234,
        241, 254, 264, 292, 297, 301, 311, 320, 324, 368, 382, 391, 395, 398, 404,
        406, 413, 435, 443, 475, 486, 490, 498, 504, 515, 524, 577, 580, 584, 588,
        592, 1265, 1292, 1308, 1321, 1334, 1354, 1375, 1395, 1430, 1446, 1468, 1477,
        1481, 1492, 1496, 1499, 1503, 1505, 1509, 1521, 1535, 1541, 1550, 1554, 1558,
        1615, 1717, 1727, 1749, 2131, 2139, 2161, 2168, 2186, 10036, 10069, 10551,
        10607, 10662, 10695, 10736, 10776, 10798, 10823, 10841, 10872, 10908, 10943,
        10975, 11002, 11037, 11070, 11107, 11141, 11178, 11215, 11237
    ]
    
    def __init__(self, api_url: Optional[str] = None, mock_mode: bool = True, 
                 route_ids: Optional[List[int]] = None):
        """
        Инициализация парсера.
        
        Args:
            api_url: URL API (если None, используется из Config)
            mock_mode: Если True, генерирует тестовые данные вместо реального API
            route_ids: Список ID маршрутов для запроса
        """
        self.api_url = api_url or Config.API_BASE_URL
        self.mock_mode = mock_mode
        self.route_ids = route_ids or self.DEFAULT_ROUTE_IDS
        self.session_id = f"{int(time.time())}_{random.randint(1000, 9999)}"
        self.wuid = random.randint(100000000000, 999999999999)
        self.region_id = 66002  # Свердловская область
        self.content_type = 26  # Тип контента для API
        
        # UUID сессии (генерируется один раз)
        self.session_uuid = f"{self.session_id[:8]}-{self.session_id[8:12]}-4{self.session_id[13:16]}-{self.session_id[16:20]}-{self.session_id[20:32]}"
    
    def fetch_public_transport(self) -> List[TransportObservation]:
        """
        Единичный запрос к API общественного транспорта.
        
        Формат запроса соответствует API ЕКТЦ:
        POST https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/php/apiRequest.php
        Body: {"t":"uuid","ct":26,"cd":"getVehiclesAnimation.php","reg":66002,"data":{"wuid":...,"rids":"1,5,11,...","curk":0}}
        
        Returns:
            Список наблюдений
        """
        if self.mock_mode:
            return self._generate_mock_data()
        
        # Реальный запрос к API
        try:
            return self._fetch_real_api()
        except Exception as e:
            print(f"Ошибка при запросе API: {e}")
            return []
    
    def _build_request_body(self) -> str:
        """
        Построение тела запроса для API.
        
        Returns:
            JSON строка запроса
        """
        rids_str = ",".join(map(str, self.route_ids))
        
        request_data = {
            "t": self.session_uuid,
            "ct": self.content_type,
            "cd": "getVehiclesAnimation.php",
            "reg": self.region_id,
            "data": {
                "wuid": self.wuid,
                "rids": rids_str,
                "curk": 0
            }
        }
        
        return json.dumps(request_data, ensure_ascii=False)
    
    def _fetch_real_api(self) -> List[TransportObservation]:
        """
        Реальный HTTP-запрос к API ЕКТЦ.
        
        Returns:
            Список наблюдений
        """
        url = "https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/php/apiRequest.php"
        
        # Заголовки из примера curl
        headers = {
            "Content-Type": "text/plain;charset=UTF-8",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 YaBrowser/26.3.0.0 Safari/537.36",
            "Referer": "https://xn--80axnakf7a.xn--80acgfbsl1azdqr.xn--p1ai/",
            "sec-ch-ua-platform": '"Windows"',
            "sec-ch-ua": '"Not(A:Brand";v="8", "Chromium";v="144", "YaBrowser";v="26.3", "Yowser";v="2.5"',
            "sec-ch-ua-mobile": "?0",
        }
        
        body = self._build_request_body()
        
        req = urllib.request.Request(
            url,
            data=body.encode('utf-8'),
            headers=headers,
            method='POST'
        )
        
        with urllib.request.urlopen(req, timeout=Config.API_TIMEOUT_SEC) as response:
            raw_data = response.read().decode('utf-8')
            data = json.loads(raw_data)
            
            return self._parse_response(data)
    
    def _parse_response(self, data: Dict[str, Any]) -> List[TransportObservation]:
        """
        Парсинг ответа API.
        
        Ожидаемый формат ответа:
        {
            "r": "ok",
            "data": {
                "maxkey": 525590,
                "anims": [
                    {
                        "key": 524822,
                        "gosNum": "м 510 вм 196",
                        "navTime": "2026-04-07T05:40:42",
                        "lat": 56.779506,
                        "lng": 60.697959,
                        "speed": 7,
                        "dir": 228,
                        "rid": 180,
                        "srid": 181,
                        "rtype": "А",
                        "rnum": "83",
                        "deviceCode": "862059066953301"
                    }
                ]
            }
        }
        """
        observations = []
        
        # Извлекаем массив anims из ответа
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
                # Парсинг времени навигации
                nav_time_str = item.get('navTime', '')
                timestamp = time.time()
                if nav_time_str:
                    try:
                        dt = datetime.fromisoformat(nav_time_str.replace('Z', '+00:00'))
                        timestamp = dt.timestamp()
                    except (ValueError, TypeError):
                        pass
                
                obs = TransportObservation(
                    device_code=str(item.get('deviceCode', '')),
                    lat=float(item.get('lat', 0)),
                    lon=float(item.get('lng', 0)),  # API использует 'lng' вместо 'lon'
                    speed=float(item.get('speed', 0)),
                    timestamp=timestamp,
                    rtype=item.get('rtype', ''),
                    route=str(item.get('rnum', '')),
                    rid=int(item.get('rid', 0)),
                    srid=int(item.get('srid', 0))
                )
                
                # Фильтр только общественного транспорта
                if obs.is_public:
                    observations.append(obs)
                    
            except (ValueError, TypeError) as e:
                continue
        
        return observations
    
    def _generate_mock_data(self, num_vehicles: int = 50) -> List[TransportObservation]:
        """
        Генерация тестовых данных для отладки.
        
        Args:
            num_vehicles: Количество транспортных средств
            
        Returns:
            Список наблюдений
        """
        observations = []
        
        # Координаты центра Екатеринбурга
        center_lat = 56.8389
        center_lon = 60.6057
        
        rtypes = ['А', 'Тб', 'Тм']
        routes = ['01', '05', '13', '24', '32', '40', '57', '61', '77', '88']
        route_ids = [1, 5, 11, 90, 117, 134, 152, 180, 185, 189]
        
        for i in range(num_vehicles):
            # Случайное смещение от центра (в пределах ~5 км)
            lat_offset = random.uniform(-0.05, 0.05)
            lon_offset = random.uniform(-0.05, 0.05)
            
            # Случайная скорость (5-60 км/ч, большинство 20-45)
            if random.random() < 0.1:
                speed = random.uniform(0, 5)  # Остановившиеся (будут отфильтрованы)
            elif random.random() < 0.3:
                speed = random.uniform(5, 25)  # Медленное движение
            else:
                speed = random.uniform(25, 55)  # Нормальное движение
            
            obs = TransportObservation(
                device_code=f"VEH{i:04d}",
                lat=center_lat + lat_offset,
                lon=center_lon + lon_offset,
                speed=speed,
                timestamp=time.time(),
                rtype=random.choice(rtypes),
                route=random.choice(routes),
                rid=random.choice(route_ids),
                srid=random.randint(1, 500)
            )
            
            if obs.is_public:
                observations.append(obs)
        
        return observations
    
    def collect_cycles(self) -> List[List[TransportObservation]]:
        """
        Сбор данных в 3 цикла по 30 секунд.
        
        Returns:
            Список циклов, каждый цикл — список наблюдений
        """
        all_cycles = []
        
        for cycle in range(1, Config.NUM_CYCLES + 1):
            print(f"Цикл сбора {cycle}/{Config.NUM_CYCLES}...")
            
            data = self.fetch_public_transport()
            all_cycles.append(data)
            
            print(f"  Получено {len(data)} наблюдений")
            
            # Пауза между циклами (кроме последнего)
            if cycle < Config.NUM_CYCLES:
                time.sleep(Config.COLLECTION_INTERVAL_SEC)
        
        return all_cycles
    
    def aggregate_speeds(
        self, 
        cycles: List[List[TransportObservation]],
        graph: 'TrafficGraph'
    ) -> Dict[int, List[float]]:
        """
        Агрегация скоростей по сегментам.
        
        Формулы (3.2)-(3.4):
        - u_l^{veh}(t) = (1/N_l^{veh})·Σ v_{lj}^{veh}(t)
        - δ_l^{veh}(t) = N_l^{veh}(t)/N_l(t)
        - u_l(t) = Σ δ_l^{veh}(t)·u_l^{veh}(t)
        
        Args:
            cycles: Данные всех циклов
            graph: Граф транспортной сети для маппинга
            
        Returns:
            Dict[seg_id, List[speeds]] — скорости по сегментам
        """
        from .models import TrafficGraph, GeoPoint
        
        segment_speeds: Dict[int, List[float]] = {}
        
        for cycle_data in cycles:
            for obs in cycle_data:
                # Фильтрация по минимальной скорости
                if obs.speed < Config.MIN_VALID_SPEED_KMH:
                    continue
                
                # Маппинг к сегменту
                point = GeoPoint(lat=obs.lat, lon=obs.lon)
                seg_id = graph.match_point_to_segment(point, Config.MATCH_THRESHOLD_M)
                
                if seg_id is not None:
                    if seg_id not in segment_speeds:
                        segment_speeds[seg_id] = []
                    segment_speeds[seg_id].append(obs.speed)
        
        return segment_speeds


def load_observations_from_json(filepath: str) -> List[TransportObservation]:
    """
    Загрузка наблюдений из JSON файла.
    
    Args:
        filepath: Путь к файлу
        
    Returns:
        Список наблюдений
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    observations = []
    for item in data:
        obs = TransportObservation(
            device_code=str(item.get('device_code', '')),
            lat=float(item.get('lat', 0)),
            lon=float(item.get('lon', 0)),
            speed=float(item.get('speed', 0)),
            timestamp=float(item.get('timestamp', time.time())),
            rtype=item.get('rtype', ''),
            route=str(item.get('route', ''))
        )
        if obs.is_public:
            observations.append(obs)
    
    return observations


def save_observations_to_json(observations: List[TransportObservation], filepath: str):
    """
    Сохранение наблюдений в JSON файл.
    
    Args:
        observations: Список наблюдений
        filepath: Путь к файлу
    """
    data = [obs.to_dict() for obs in observations]
    
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
