"""Güvenlik kuralları (capabilities.yaml -> safety.rules).

Kurallar nesne ADINA bakmaz; sahnedeki nesnenin türüne (type) ve özelliklerine (properties)
bakar. Örnek: sembolik sahnede kahve {"hot": true} özelliğini taşır, dizüstü bilgisayarın türü
"laptop"tur; "hot_on_electronics" kuralı bu ikisinin aynı yüzeye bırakılmasını engeller.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.interfaces import SceneGraph, SceneObject

from .capabilities import ObjectMatcher, SafetyRule


@dataclass(frozen=True)
class SafetyViolation:
    rule: SafetyRule
    carried: SceneObject
    surface: SceneObject

    def describe(self) -> str:
        return (f"{self.rule.description} [kural: {self.rule.id}; taşınan: {self.carried.id} "
                f"(tür={self.carried.type}, özellikler={_true_props(self.carried)}); "
                f"hedefteki: {self.surface.id} (tür={self.surface.type}, "
                f"özellikler={_true_props(self.surface)})]")


def _true_props(obj: SceneObject) -> list[str]:
    return sorted(k for k, v in obj.properties.items() if v)


def matches(obj: SceneObject, matcher: ObjectMatcher) -> bool:
    """Nesne, eşleyicideki özelliklerden birini taşıyorsa veya türü listedeyse True."""
    if any(obj.properties.get(prop, False) for prop in matcher.any_property):
        return True
    obj_type = obj.type.lower()
    return any(obj_type == t.lower() for t in matcher.any_type)


def surfaces_at(scene: SceneGraph, location_id: str, carried_id: str | None,
                surface_object_id: str | None = None) -> list[SceneObject]:
    """Bırakma hedefindeki nesneler: hedef olarak verilen nesne + o konumdaki tüm nesneler."""
    found: dict[str, SceneObject] = {}
    for obj in scene.objects:
        if obj.id == carried_id:
            continue
        if obj.id == surface_object_id or obj.location == location_id:
            found[obj.id] = obj
    return list(found.values())


def check_place(scene: SceneGraph, carried: SceneObject, location_id: str,
                rules: list[SafetyRule], surface_object_id: str | None = None,
                action: str = "place") -> list[SafetyViolation]:
    """``carried`` nesnesinin ``location_id`` konumuna bırakılmasının ihlal ettiği kurallar."""
    violations: list[SafetyViolation] = []
    surfaces = surfaces_at(scene, location_id, carried.id, surface_object_id)
    for rule in rules:
        if rule.action != action or not matches(carried, rule.carried):
            continue
        for surface in surfaces:
            if matches(surface, rule.surface):
                violations.append(SafetyViolation(rule=rule, carried=carried, surface=surface))
    return violations
