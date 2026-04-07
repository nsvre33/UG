"""
Фундаментальная диаграмма де Ромпа для макроскопической модели транспортных потоков.

Реализует формулы (3.6), (3.7), (3.8) из технического задания.
"""

import math
from typing import Optional
from dataclasses import dataclass

from .config import RoadType, Config


@dataclass
class FDBounds:
    """Физические границы фундаментальной диаграммы."""
    u0: float       # Свободная скорость (км/ч)
    kj: float       # Плотность затора (veh/км)
    kc: float       # Критическая плотность (veh/км)
    uc: float       # Критическая скорость (км/ч)
    qc: float       # Пропускная способность (veh/ч)
    alpha: float    # Параметр свободной ветви
    beta: float     # Параметр заторной ветви
    gamma: float    # Параметр непрерывности


class FundamentalDiagram:
    """
    Фундаментальная диаграмма де Ромпа.
    
    Связывает плотность k, скорость u и поток q через соотношения:
    - q = k·u (базовое соотношение 1.1)
    - u(k) = u0·(1 - α·k) при k ≤ kc (свободная ветвь)
    - u(k) = γ·(1/k - 1/kj)^β при k > kc (заторная ветвь)
    """
    
    def __init__(self, road_type: str = 'default', lanes: int = 1):
        """
        Инициализация фундаментальной диаграммы.
        
        Args:
            road_type: Тип дороги (motorway, trunk, primary, secondary, tertiary)
            lanes: Количество полос движения
        """
        params = RoadType.get_params(road_type)
        
        self.road_type = road_type
        self.lanes = lanes
        
        # Базовые параметры
        self.u0 = params['u0']                    # Свободная скорость
        self.kj_per_lane = params['kj_per_lane']  # Плотность затора на полосу
        self.kj = self.kj_per_lane * lanes        # Полная плотность затора
        self.kc_ratio = params['kc_ratio']        # Отношение kc/kj
        self.a_r = params['alpha']                # Параметр a_r (из таблицы)
        self.beta = params['beta']                # Параметр β
        
        # Вычисляемые параметры
        self.kc = self.kc_ratio * self.kj         # Критическая плотность
        
        # Параметр α для свободной ветви: u(k) = u0·(1 - α·k/kj)
        # На критической точке: uc = u0·(1 - α·kc/kj) = u0·(1 - α·kc_ratio)
        # Из таблицы a_r — это параметр, связанный с формой кривой
        # α = a_r / kj для правильной размерности
        self.alpha = self.a_r / self.kj
        
        # Критическая скорость (на границе ветвей)
        self.uc = self.u0 * (1 - self.alpha * self.kc)
        
        # Параметр γ для непрерывности (формула 3.7)
        self.gamma = self._compute_gamma()
        
        # Пропускная способность
        self.qc = self.kc * self.uc
        
        # Проверка физических границ
        self._validate_bounds()
    
    def _compute_gamma(self) -> float:
        """
        Вычисление параметра γ для обеспечения непрерывности (формула 3.7).
        
        γ = u0·(1 - α·kc) / (1/kc - 1/kj)^β
        """
        numerator = self.u0 * (1 - self.alpha * self.kc)
        denominator = (1.0 / self.kc - 1.0 / self.kj) ** self.beta
        
        if denominator <= 0:
            return self.u0 * self.kc
        
        return numerator / denominator
    
    def _validate_bounds(self):
        """Проверка физических границ."""
        assert self.u0 > 0, "Свободная скорость должна быть положительной"
        assert self.kj > 0, "Плотность затора должна быть положительной"
        assert 0 < self.kc_ratio < 1, "Отношение kc/kj должно быть в (0, 1)"
        assert self.alpha > 0, "Параметр α должен быть положительным"
        assert self.beta > 0, "Параметр β должен быть положительным"
    
    def speed_from_density(self, k: float) -> float:
        """
        Вычисление скорости по плотности (формула 3.6).
        
        u(k) = u0·(1 - α·k),           при k ≤ kc
        u(k) = γ·(1/k - 1/kj)^β,       при k > kc
        
        Args:
            k: Плотность (veh/км)
            
        Returns:
            Скорость (км/ч)
        """
        # Физические ограничения
        k = max(0.0, min(k, self.kj))
        
        if k <= 0:
            return self.u0  # Свободный поток
        
        if k >= self.kj:
            return 0.0  # Полный затор
        
        if k <= self.kc:
            # Свободная ветвь
            u = self.u0 * (1 - self.alpha * k)
        else:
            # Заторная ветвь
            term = (1.0 / k - 1.0 / self.kj)
            if term <= 0:
                return 0.0
            u = self.gamma * (term ** self.beta)
        
        # Физические ограничения
        return max(0.0, min(self.u0, u))
    
    def density_from_speed(self, u: float) -> float:
        """
        Вычисление плотности по скорости (формула 3.8).
        
        k(u) = (1 - u/u0)/α,                    при u ≥ uc
        k(u) = 1 / ((u/γ)^(1/β) + 1/kj),       при u < uc
        
        Args:
            u: Скорость (км/ч)
            
        Returns:
            Плотность (veh/км)
        """
        # Физические ограничения
        u = max(0.0, min(u, self.u0))
        
        if u >= self.u0:
            return 0.0  # Свободный поток
        
        if u <= 0:
            return self.kj  # Полный затор
        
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
            
            # k = 1 / (ratio^(1/β) + 1/kj)
            power = 1.0 / self.beta
            term = ratio ** power
            k = 1.0 / (term + 1.0 / self.kj)
        
        # Физические ограничения
        return max(0.0, min(self.kj, k))
    
    def flow(self, k: Optional[float] = None, u: Optional[float] = None) -> float:
        """
        Вычисление потока по формуле q = k·u (формула 1.1).
        
        Args:
            k: Плотность (veh/км)
            u: Скорость (км/ч)
            
        Returns:
            Поток (veh/ч)
        """
        if k is not None and u is not None:
            # Оба параметра заданы
            k = max(0.0, min(k, self.kj))
            u = max(0.0, min(u, self.u0))
            return k * u
        
        elif k is not None:
            # Задана только плотность, вычисляем скорость
            k = max(0.0, min(k, self.kj))
            u = self.speed_from_density(k)
            return k * u
        
        elif u is not None:
            # Задана только скорость, вычисляем плотность
            u = max(0.0, min(u, self.u0))
            k = self.density_from_speed(u)
            return k * u
        
        else:
            return 0.0
    
    def congestion_score(self, k: Optional[float] = None, u: Optional[float] = None) -> float:
        """
        Вычисление балла загруженности (1-10).
        
        score = 1 + 9·(k/kj)^1.5
        
        Args:
            k: Плотность (veh/км)
            u: Скорость (км/ч) — если задана, вычисляется k
            
        Returns:
            Балл загруженности (1-10)
        """
        if k is None and u is not None:
            k = self.density_from_speed(u)
        elif k is None:
            return 1.0  # Минимальный балл
        
        k = max(0.0, min(k, self.kj))
        ratio = k / self.kj
        
        score = 1 + 9 * (ratio ** 1.5)
        return max(1.0, min(10.0, score))
    
    def get_bounds(self) -> FDBounds:
        """Получение всех параметров диаграммы."""
        return FDBounds(
            u0=self.u0,
            kj=self.kj,
            kc=self.kc,
            uc=self.uc,
            qc=self.qc,
            alpha=self.alpha,
            beta=self.beta,
            gamma=self.gamma
        )
    
    def validate_physical_consistency(self, k: float, u: float) -> tuple[bool, str]:
        """
        Проверка физической согласованности пары (k, u).
        
        Returns:
            (is_valid, message)
        """
        # Проверка отрицательных значений
        if k < 0:
            return False, f"Отрицательная плотность: {k}"
        if u < 0:
            return False, f"Отрицательная скорость: {u}"
        
        # Проверка границ
        if k > self.kj * 1.01:  # 1% допуск
            return False, f"Плотность {k} превышает kj={self.kj}"
        if u > self.u0 * 1.01:  # 1% допуск
            return False, f"Скорость {u} превышает u0={self.u0}"
        
        # Проверка соответствия FD
        u_expected = self.speed_from_density(k)
        diff = abs(u - u_expected)
        if diff > Config.SPEED_CONSISTENCY_TOL:
            return False, f"Несогласованность: u={u}, u(k)={u_expected:.2f}"
        
        return True, "OK"
    
    def __repr__(self) -> str:
        return (f"FundamentalDiagram({self.road_type}, lanes={self.lanes}, "
                f"u0={self.u0}, kj={self.kj:.1f}, qc={self.qc:.0f})")
