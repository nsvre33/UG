"""
Тесты для математической модели транспортных потоков.

Проверяет:
1. Фундаментальную диаграмму (формулы 3.6, 3.7, 3.8)
2. Физические границы
3. Распространение по графу
4. Сохранение потока
"""

import unittest
import sys
import os

# Добавляем src в path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.config import Config, RoadType
from src.fundamental_diagram import FundamentalDiagram
from src.models import GeoPoint, RoadSegment, TrafficGraph, TurnMatrix


class TestFundamentalDiagram(unittest.TestCase):
    """Тесты фундаментальной диаграммы де Ромпа."""
    
    def setUp(self):
        self.fd = FundamentalDiagram('primary', lanes=2)
    
    def test_free_flow(self):
        """Тест 1: Свободный поток.
        
        Вход: u = u0 = 70 км/ч
        Ожидается: k ≈ 0, score ≈ 1
        """
        u0 = self.fd.u0
        
        # Плотность из скорости u0
        k = self.fd.density_from_speed(u0)
        self.assertAlmostEqual(k, 0.0, places=5)
        
        # Скорость из плотности 0
        u = self.fd.speed_from_density(0.0)
        self.assertAlmostEqual(u, u0, places=5)
        
        # Балл загруженности
        score = self.fd.congestion_score(k=0.0)
        self.assertAlmostEqual(score, 1.0, places=5)
    
    def test_jam_conditions(self):
        """Тест 2: Затор.
        
        Вход: u = 5 км/ч
        Ожидается: k ≈ kj, score ≈ 10
        """
        u_jam = 5.0
        
        # Плотность из низкой скорости
        k = self.fd.density_from_speed(u_jam)
        
        # Должна быть близка к kj
        self.assertGreater(k, 0.8 * self.fd.kj)
        
        # Балл загруженности должен быть высоким
        score = self.fd.congestion_score(k=k)
        self.assertGreater(score, 8.0)
    
    def test_physical_bounds_density(self):
        """Проверка границ плотности."""
        # Отрицательная плотность → 0
        u = self.fd.speed_from_density(-10)
        self.assertEqual(u, self.fd.u0)
        
        # Плотность > kj → kj
        u = self.fd.speed_from_density(self.fd.kj * 2)
        self.assertEqual(u, 0.0)
    
    def test_physical_bounds_speed(self):
        """Проверка границ скорости."""
        # Отрицательная скорость → kj
        k = self.fd.density_from_speed(-10)
        self.assertEqual(k, self.fd.kj)
        
        # Скорость > u0 → 0
        k = self.fd.density_from_speed(self.fd.u0 * 2)
        self.assertEqual(k, 0.0)
    
    def test_fd_consistency(self):
        """Проверка согласованности u(k) и k(u)."""
        # Тестируем на различных точках
        test_densities = [0.1 * self.fd.kj * i for i in range(1, 10)]
        
        for k in test_densities:
            u = self.fd.speed_from_density(k)
            k_back = self.fd.density_from_speed(u)
            
            # Обратное преобразование должно возвращать исходную плотность
            self.assertAlmostEqual(k, k_back, delta=1.0)
    
    def test_flow_calculation(self):
        """Проверка расчёта потока q = k·u."""
        k = 20.0  # veh/км
        u = self.fd.speed_from_density(k)
        q = self.fd.flow(k=k)
        
        # q должно равняться k·u
        expected_q = k * u
        self.assertAlmostEqual(q, expected_q, places=5)
    
    def test_critical_point(self):
        """Проверка критической точки (kc, uc)."""
        # На критической плотности скорость должна быть uc
        u_at_kc = self.fd.speed_from_density(self.fd.kc)
        self.assertAlmostEqual(u_at_kc, self.fd.uc, places=5)
    
    def test_different_road_types(self):
        """Проверка разных типов дорог."""
        types = ['motorway', 'trunk', 'primary', 'secondary', 'tertiary']
        
        prev_u0 = float('inf')
        prev_kj = 0
        
        for rtype in types:
            fd = FundamentalDiagram(rtype, lanes=1)
            
            # u0 должен уменьшаться от motorway к tertiary
            self.assertLessEqual(fd.u0, prev_u0)
            prev_u0 = fd.u0
            
            # kj тоже обычно уменьшается
            self.assertGreater(fd.kj, 0)
            self.assertLess(fd.kj, 150)  # Разумный предел


class TestGeoPoint(unittest.TestCase):
    """Тесты гео-точек."""
    
    def test_distance_calculation(self):
        """Проверка расчёта расстояния."""
        # Точки с известным расстоянием (~111 км на градус широты)
        p1 = GeoPoint(lat=56.0, lon=60.0)
        p2 = GeoPoint(lat=57.0, lon=60.0)
        
        dist = p1.distance_to(p2)
        
        # Ожидаем ~111 км
        self.assertGreater(dist, 110000)
        self.assertLess(dist, 112000)
    
    def test_same_point(self):
        """Расстояние до той же точки = 0."""
        p = GeoPoint(lat=56.8389, lon=60.6057)
        self.assertEqual(p.distance_to(p), 0.0)


class TestTrafficGraph(unittest.TestCase):
    """Тесты графа транспортной сети."""
    
    def test_segment_matching(self):
        """Проверка маппинга точек к сегментам."""
        graph = TrafficGraph()
        
        # Создаём тестовый сегмент
        seg = RoadSegment(
            segment_id=1,
            name="Test Street",
            road_type="primary",
            lanes=2,
            length_m=500,
            from_node=1,
            to_node=2,
            start=GeoPoint(lat=56.8, lon=60.6),
            end=GeoPoint(lat=56.81, lon=60.61)
        )
        graph.add_segment(seg)
        
        # Точка рядом с серединой сегмента
        point = GeoPoint(lat=56.805, lon=60.605)
        matched_id = graph.match_point_to_segment(point, threshold_m=1000)
        
        self.assertEqual(matched_id, 1)
        
        # Точка далеко от сегмента
        far_point = GeoPoint(lat=57.0, lon=61.0)
        matched_id = graph.match_point_to_segment(far_point, threshold_m=1000)
        
        self.assertIsNone(matched_id)


class TestTurnMatrix(unittest.TestCase):
    """Тесты матрицы поворотов."""
    
    def test_probability_sum(self):
        """Проверка условия сохранения потока (формула 2.4)."""
        matrix = TurnMatrix(node_id=1)
        
        # Устанавливаем вероятности
        matrix.set_probability(10, 20, 0.3)
        matrix.set_probability(10, 21, 0.5)
        matrix.set_probability(10, 22, 0.2)
        
        # Сумма должна быть 1
        self.assertTrue(matrix.validate())
    
    def test_normalization(self):
        """Проверка нормализации."""
        matrix = TurnMatrix(node_id=1)
        
        # Ненормированные вероятности
        matrix.set_probability(10, 20, 30)
        matrix.set_probability(10, 21, 50)
        matrix.set_probability(10, 22, 20)
        
        matrix.normalize()
        
        # После нормализации сумма должна быть 1
        total = sum(matrix.get_outgoing_probs(10).values())
        self.assertAlmostEqual(total, 1.0, places=5)


class TestPhysicalConsistency(unittest.TestCase):
    """Тесты физической согласованности."""
    
    def test_no_negative_values(self):
        """Проверка отсутствия отрицательных значений."""
        fd = FundamentalDiagram('primary', lanes=2)
        
        # Тестируем экстремальные значения
        for k in [-100, -10, -1, 0, fd.kj, fd.kj * 2]:
            u = fd.speed_from_density(k)
            self.assertGreaterEqual(u, 0)
            self.assertLessEqual(u, fd.u0)
        
        for u in [-100, -10, -1, 0, fd.u0, fd.u0 * 2]:
            k = fd.density_from_speed(u)
            self.assertGreaterEqual(k, 0)
            self.assertLessEqual(k, fd.kj)
    
    def test_flow_conservation(self):
        """Тест 4: Сохранение потока.
        
        Узел с 2 входами (q=100, q=200) и 3 выходами
        Ожидается: Σq_out = Σq_in = 300
        """
        # Моделируем узел с поворотами
        matrix = TurnMatrix(node_id=1)
        
        # Вход 1: распределяется по 2 выходам
        matrix.set_probability(1, 10, 0.6)
        matrix.set_probability(1, 11, 0.4)
        
        # Вход 2: распределяется по 3 выходам
        matrix.set_probability(2, 10, 0.3)
        matrix.set_probability(2, 11, 0.5)
        matrix.set_probability(2, 12, 0.2)
        
        # Входящие потоки
        q_in_1 = 100
        q_in_2 = 200
        
        # Вычисляем исходящие потоки
        q_out = {10: 0, 11: 0, 12: 0}
        
        q_out[10] += q_in_1 * matrix.get_probability(1, 10)
        q_out[11] += q_in_1 * matrix.get_probability(1, 11)
        
        q_out[10] += q_in_2 * matrix.get_probability(2, 10)
        q_out[11] += q_in_2 * matrix.get_probability(2, 11)
        q_out[12] += q_in_2 * matrix.get_probability(2, 12)
        
        total_in = q_in_1 + q_in_2
        total_out = sum(q_out.values())
        
        self.assertAlmostEqual(total_in, total_out, places=5)


class TestCongestionScore(unittest.TestCase):
    """Тесты балла загруженности."""
    
    def test_score_range(self):
        """Балл должен быть в диапазоне [1, 10]."""
        fd = FundamentalDiagram('primary', lanes=2)
        
        for k_ratio in [0, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5]:
            k = k_ratio * fd.kj
            score = fd.congestion_score(k=k)
            
            self.assertGreaterEqual(score, 1.0)
            self.assertLessEqual(score, 10.0)
    
    def test_score_monotonicity(self):
        """Балл должен расти с плотностью."""
        fd = FundamentalDiagram('primary', lanes=2)
        
        prev_score = 0
        for k_ratio in [i * 0.1 for i in range(11)]:
            k = k_ratio * fd.kj
            score = fd.congestion_score(k=k)
            
            self.assertGreaterEqual(score, prev_score)
            prev_score = score


if __name__ == '__main__':
    unittest.main(verbosity=2)
