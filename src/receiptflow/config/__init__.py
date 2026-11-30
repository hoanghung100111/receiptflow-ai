"""Configuration package exposing immutable settings models."""

from receiptflow.config.loader import SettingsLoader
from receiptflow.config.settings import AppSettings

__all__ = ["AppSettings", "SettingsLoader"]
