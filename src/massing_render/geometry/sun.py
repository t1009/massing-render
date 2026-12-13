"""太陽の位置（NOAA の太陽計算の式）。

光と影は、資料の日時と緯度経度から計算した太陽で当てる。空の画像（HDRI）では照らさない。
空の画像で照らすと、影の向きが資料の日時と合わないため（spec「素材と空」）。
大気の屈折は入れない（地平線近くで 0.5° ほど低く出るが、パースの影には効かない）。
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

_J2000 = dt.datetime(2000, 1, 1, 12, 0, tzinfo=dt.UTC)


@dataclass(frozen=True)
class SunPosition:
    """太陽の位置。方位は真北から時計回りの度、高さは地平線からの度。"""

    azimuth: float
    elevation: float
    #: 赤緯 [度]
    declination: float
    #: 均時差 [分]
    equation_of_time: float


def sun_position(when: dt.datetime, latitude: float, longitude: float) -> SunPosition:
    """日時（タイムゾーンつき）と緯度経度（東経・北緯が正）から太陽の位置を出す。"""
    if when.tzinfo is None:
        raise ValueError("日時にはタイムゾーンが要ります")
    utc = when.astimezone(dt.UTC)
    jd = 2451545.0 + (utc - _J2000).total_seconds() / 86400.0
    jc = (jd - 2451545.0) / 36525.0

    mean_long = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360
    mean_anom = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    ecc = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    m = math.radians(mean_anom)
    center = (
        math.sin(m) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
        + math.sin(2 * m) * (0.019993 - 0.000101 * jc)
        + math.sin(3 * m) * 0.000289
    )
    true_long = mean_long + center
    omega = math.radians(125.04 - 1934.136 * jc)
    app_long = true_long - 0.00569 - 0.00478 * math.sin(omega)
    mean_obliq = 23 + (26 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60) / 60
    obliq = mean_obliq + 0.00256 * math.cos(omega)
    decl = math.degrees(math.asin(math.sin(math.radians(obliq)) * math.sin(math.radians(app_long))))

    y = math.tan(math.radians(obliq / 2)) ** 2
    l0 = math.radians(mean_long)
    eot = 4 * math.degrees(
        y * math.sin(2 * l0)
        - 2 * ecc * math.sin(m)
        + 4 * ecc * y * math.sin(m) * math.cos(2 * l0)
        - 0.5 * y * y * math.sin(4 * l0)
        - 1.25 * ecc * ecc * math.sin(2 * m)
    )

    minutes = utc.hour * 60 + utc.minute + utc.second / 60 + utc.microsecond / 6e7
    true_solar = (minutes + eot + 4 * longitude) % 1440
    hour_angle = true_solar / 4 - 180  # 南中で 0、午後が正

    lat, d, ha = math.radians(latitude), math.radians(decl), math.radians(hour_angle)
    cos_zen = math.sin(lat) * math.sin(d) + math.cos(lat) * math.cos(d) * math.cos(ha)
    zen = math.acos(max(-1.0, min(1.0, cos_zen)))
    elevation = 90 - math.degrees(zen)

    denom = math.cos(lat) * math.sin(zen)
    if abs(denom) < 1e-12:
        azimuth = 180.0 if latitude > decl else 0.0
    else:
        c = max(-1.0, min(1.0, (math.sin(lat) * math.cos(zen) - math.sin(d)) / denom))
        a = math.degrees(math.acos(c))
        azimuth = (a + 180) % 360 if hour_angle > 0 else (540 - a) % 360
    return SunPosition(azimuth, elevation, decl, eot)


def sun_direction(azimuth: float, elevation: float, north: float) -> tuple[float, float, float]:
    """太陽の方へ向かう単位ベクトル（図面の座標）。

    north は真北の向き（図面の上 +y から時計回りの度）。方位は真北から時計回りなので、
    図面の上から時計回りに north + azimuth の向き。
    """
    th = math.radians(north + azimuth)
    el = math.radians(elevation)
    return (math.sin(th) * math.cos(el), math.cos(th) * math.cos(el), math.sin(el))
