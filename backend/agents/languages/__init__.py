"""
Language registry and multi-language detection utilities.
"""

import re
from typing import Optional

from .base import CrashParseResult, LanguagePlugin
from .builtins import BUILTIN_PLUGINS


class LanguageRegistry:
    """Central registry of supported language plugins."""

    def __init__(self, plugins: list[LanguagePlugin]):
        self._plugins: dict[str, LanguagePlugin] = {}
        self._aliases: dict[str, LanguagePlugin] = {}
        for plugin in plugins:
            self.register(plugin)

    def register(self, plugin: LanguagePlugin) -> None:
        self._plugins[plugin.canonical] = plugin
        self._aliases[plugin.canonical] = plugin
        for alias in plugin.aliases:
            self._aliases[alias.lower()] = plugin

    def get(self, name: Optional[str]) -> LanguagePlugin:
        if name:
            key = name.strip().lower()
            if key in self._aliases:
                return self._aliases[key]
        return self._plugins["python"]

    def normalize(self, name: Optional[str]) -> str:
        return self.get(name).canonical

    def has(self, name: Optional[str]) -> bool:
        return bool(name and name.strip().lower() in self._aliases)

    def all_plugins(self) -> list[LanguagePlugin]:
        return list(self._plugins.values())

    def all_extensions(self) -> tuple[str, ...]:
        exts: list[str] = []
        for plugin in self._plugins.values():
            exts.extend(plugin.extensions)
        return tuple(dict.fromkeys(exts))

    def images_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for plugin in self._plugins.values():
            mapping[plugin.canonical] = plugin.docker_image
            for alias in plugin.aliases:
                mapping[alias] = plugin.docker_image
        return mapping

    def detect_from_text(self, text: str) -> Optional[str]:
        """Infer language from fenced code blocks or file extensions in issue text."""
        fences = re.findall(r"```([a-zA-Z0-9_+-]+)\s*\n", text)
        for tag in fences:
            if self.has(tag):
                return self.normalize(tag)

        # Fallback: inspect file extensions mentioned in stack traces / text
        for ext_match in re.findall(r"\.[a-zA-Z0-9]+\b", text):
            ext_lower = ext_match.lower()
            for plugin in self._plugins.values():
                if ext_lower in plugin.extensions:
                    return plugin.canonical
        return None

    def extract_code_blocks(self, text: str, language: Optional[str] = None) -> list[str]:
        """Extract fenced code blocks matching language (or any code block)."""
        if language and self.has(language):
            plugin = self.get(language)
            tags = "|".join(re.escape(t) for t in plugin.fence_tags)
            if tags:
                blocks = re.findall(rf"```(?:{tags})?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
                if blocks:
                    return [b.strip() for b in blocks if b.strip()]
        blocks = re.findall(r"```[a-zA-Z0-9_+-]*\s*([\s\S]*?)```", text)
        if blocks:
            return [b.strip() for b in blocks if b.strip()]
        return [text.strip()] if text.strip() else []


REGISTRY = LanguageRegistry(BUILTIN_PLUGINS)
LANGUAGE_IMAGES = REGISTRY.images_map()

__all__ = [
    "CrashParseResult",
    "LanguagePlugin",
    "LanguageRegistry",
    "REGISTRY",
    "LANGUAGE_IMAGES",
]
