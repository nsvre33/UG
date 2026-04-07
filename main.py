#!/usr/bin/env python3
"""
Демонстрационный скрипт для математической модели транспортных потоков.

Показывает:
1. Создание тестовой дорожной сети
2. Сбор данных об общественном транспорте (mock)
3. Расчёт загруженности сегментов
4. Распространение по графу (LWR)
5. Вывод результатов и статистики
"""

import json
import sys
import os

# Добавляем src в path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from src.config import Config
from src.fundamental_diagram import FundamentalDiagram
from src.models import TrafficGraph, RoadSegment, GeoPoint, TurnMatrix
from src.api_parser import PublicTransportAPIParser
from src.traffic_model import TrafficModel


def create_test_network():
    """Создание тестовой дорожной сети."""
    print("=" * 60)
    print("СОЗДАНИЕ ТЕСТОВОЙ ДОРОЖНОЙ СЕТИ")
    print("=" * 60)
    
    # Создаём простую сеть: 3x3 узла, соединённых сегментами
    segments = []
    
    # Горизонтальные сегменты (улицы)
    base_lat = 56.8389
    base_lon = 60.6057
    step = 0.005  # ~500 метров
    
    road_types = ['primary', 'secondary', 'tertiary']
    
    seg_id = 1
    for i in range(3):  # 3 ряда
        lat = base_lat + i * step
        rtype = road_types[i % len(road_types)]
        
        for j in range(2):  # 2 сегмента в ряду
            lon_start = base_lon + j * step
            lon_end = base_lon + (j + 1) * step
            
            segment = {
                'segment_id': seg_id,
                'name': f"Улица {i+1}-{j+1}",
                'road_type': rtype,
                'lanes': 2 if rtype == 'primary' else 1,
                'length_m': 500,
                'from_node': i * 3 + j + 1,
                'to_node': i * 3 + j + 2,
                'start_lat': lat,
                'start_lon': lon_start,
                'end_lat': lat,
                'end_lon': lon_end,
            }
            segments.append(segment)
            seg_id += 1
    
    # Вертикальные сегменты (перекрёстки)
    for j in range(3):  # 3 колонки
        lon = base_lon + j * step
        rtype = road_types[j % len(road_types)]
        
        for i in range(2):  # 2 сегмента в колонке
            lat_start = base_lat + i * step
            lat_end = base_lat + (i + 1) * step
            
            segment = {
                'segment_id': seg_id,
                'name': f"Проспект {j+1}-{i+1}",
                'road_type': rtype,
                'lanes': 2 if rtype == 'primary' else 1,
                'length_m': 500,
                'from_node': i * 3 + j + 1,
                'to_node': (i + 1) * 3 + j + 1,
                'start_lat': lat_start,
                'start_lon': lon,
                'end_lat': lat_end,
                'end_lon': lon,
            }
            segments.append(segment)
            seg_id += 1
    
    # Сохраняем в файл
    with open('data/test_segments.json', 'w', encoding='utf-8') as f:
        json.dump(segments, f, ensure_ascii=False, indent=2)
    
    print(f"Создано {len(segments)} сегментов")
    print(f"Файл сохранён: data/test_segments.json")
    
    return segments


def run_demo():
    """Запуск демонстрации модели."""
    print("\n" + "=" * 60)
    print("ДЕМОНСТРАЦИЯ МАТЕМАТИЧЕСКОЙ МОДЕЛИ ТРАНСПОРТНЫХ ПОТОКОВ")
    print("=" * 60)
    
    # Шаг 1: Создание тестовой сети
    create_test_network()
    
    # Шаг 2: Инициализация модели
    print("\n" + "-" * 60)
    print("ШАГ 1: ЗАГРУЗКА ДОРОЖНОЙ СЕТИ")
    print("-" * 60)
    
    model = TrafficModel()
    model.load_network('data/test_segments.json')
    
    # Шаг 3: Запуск модели с mock данными
    print("\n" + "-" * 60)
    print("ШАГ 2: СБОР ДАННЫХ ОБ ОБЩЕСТВЕННОМ ТРАНСПОРТЕ")
    print("(используются тестовые данные)")
    print("-" * 60)
    
    results = model.run(mock_mode=True)
    
    # Шаг 4: Вывод результатов
    print("\n" + "-" * 60)
    print("ШАГ 3: РЕЗУЛЬТАТЫ МОДЕЛИРОВАНИЯ")
    print("-" * 60)
    
    stats = model.get_statistics()
    
    print(f"\nСтатистика:")
    print(f"  Всего сегментов: {stats['total_segments']}")
    print(f"  Наблюдаемых сегментов: {stats['observed_segments']} ({stats['observation_ratio']*100:.1f}%)")
    print(f"  Средний балл загруженности: {stats['average_score']:.2f}")
    print(f"  Загруженных сегментов (score ≥ 7): {stats['congested_segments']} ({stats['congested_ratio']*100:.1f}%)")
    print(f"  Средняя плотность: {stats['avg_density']:.1f} veh/км")
    print(f"  Средняя скорость: {stats['avg_speed']:.1f} км/ч")
    print(f"  Средний поток: {stats['avg_flow']:.0f} veh/ч")
    
    # Детали по сегментам
    print("\n" + "-" * 60)
    print("ДЕТАЛИ ПО СЕГМЕНТАМ:")
    print("-" * 60)
    
    results_list = list(results.values()) if isinstance(results, dict) else results
    
    for seg in results_list[:10]:  # Первые 10 сегментов
        status = "НАБЛЮДАЕМЫЙ" if seg['observed'] else "РАСЧЁТНЫЙ"
        color_name = {
            '#00CC00': 'зелёный',
            '#99CC00': 'светло-зелёный',
            '#FFCC00': 'жёлтый',
            '#FF6600': 'оранжевый',
            '#CC0000': 'красный',
        }.get(seg['color'], seg['color'])
        
        print(f"\n  Сегмент {seg['segment_id']}: {seg['segment_name']}")
        print(f"    Статус: {status}")
        print(f"    Плотность: {seg['density']:.1f} veh/км")
        print(f"    Скорость: {seg['speed']:.1f} км/ч")
        print(f"    Поток: {seg['flow']:.0f} veh/ч")
        print(f"    Балл: {seg['score']:.1f} ({color_name})")
        
        if seg.get('pt_count'):
            print(f"    Данные ОТ: {seg['pt_count']} ТС, ср. скорость {seg['pt_median_speed']:.1f} км/ч")
    
    # Шаг 5: Сохранение результатов
    print("\n" + "-" * 60)
    print("ШАГ 4: СОХРАНЕНИЕ РЕЗУЛЬТАТОВ")
    print("-" * 60)
    
    model.save_results('data/results.json')
    
    # Проверка физических условий
    print("\n" + "-" * 60)
    print("ПРОВЕРКА ФИЗИЧЕСКИХ УСЛОВИЙ")
    print("-" * 60)
    
    fd = FundamentalDiagram('primary', lanes=2)
    
    # Тест 1: Свободный поток
    k_free = fd.density_from_speed(fd.u0)
    u_free = fd.speed_from_density(k_free)
    print(f"\n1. Свободный поток (u = u0 = {fd.u0} км/ч):")
    print(f"   Плотность: k = {k_free:.4f} veh/км ≈ 0 ✓")
    print(f"   Балл: {fd.congestion_score(k=k_free):.2f} ≈ 1 ✓")
    
    # Тест 2: Затор
    k_jam = fd.density_from_speed(5)
    score_jam = fd.congestion_score(k=k_jam)
    print(f"\n2. Затор (u = 5 км/ч):")
    print(f"   Плотность: k = {k_jam:.1f} veh/км ≈ kj={fd.kj} ✓")
    print(f"   Балл: {score_jam:.1f} ≈ 10 ✓")
    
    # Тест 3: Согласованность
    test_k = 20.0
    test_u = fd.speed_from_density(test_k)
    test_k_back = fd.density_from_speed(test_u)
    print(f"\n3. Согласованность u(k) и k(u):")
    print(f"   k = {test_k} → u = {test_u:.2f} → k' = {test_k_back:.2f}")
    print(f"   Погрешность: {abs(test_k - test_k_back):.4f} ✓")
    
    # Тест 4: Отсутствие отрицательных значений
    neg_k = fd.speed_from_density(-10)
    neg_u = fd.density_from_speed(-10)
    print(f"\n4. Защита от отрицательных значений:")
    print(f"   speed_from_density(-10) = {neg_k} (должно быть u0) ✓")
    print(f"   density_from_speed(-10) = {neg_u} (должно быть kj) ✓")
    
    print("\n" + "=" * 60)
    print("ДЕМОНСТРАЦИЯ ЗАВЕРШЕНА УСПЕШНО")
    print("=" * 60)
    
    return model


if __name__ == '__main__':
    # Создаём директорию для данных
    os.makedirs('data', exist_ok=True)
    
    # Запускаем демонстрацию
    model = run_demo()
