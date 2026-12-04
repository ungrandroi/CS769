"""Configuration, workspace resources, and shared CS769 runtime services."""

from sys import modules
from . import files as io

modules[f"{__name__}.io"] = io
