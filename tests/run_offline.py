"""Явный режим без CrewAI, Streamlit и anyascii. В CI запускается обычный discover."""
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


def module(name, **attrs):
    result = ModuleType(name)
    vars(result).update(attrs)
    return result


if __name__ == "__main__":
    tests = Path(__file__).resolve().parent
    sys.path.insert(0, str(tests.parent / "src"))
    modules = {
        "crewai": module("crewai", Agent=Mock, Crew=Mock, Task=Mock, LLM=Mock,
                         Process=module("Process", sequential="sequential")),
        "crewai.tools": module("crewai.tools", BaseTool=object, tool=lambda name: lambda fn: fn),
        "crewai.crews": module("crewai.crews"),
        "crewai.crews.crew_output": module("crewai.crews.crew_output", CrewOutput=object),
        "streamlit": module("streamlit", session_state={}),
        "anyascii": module("anyascii", anyascii=Mock(side_effect=AssertionError("unexpected transliteration"))),
    }
    with patch.dict(sys.modules, modules):
        suite = unittest.defaultTestLoader.discover(str(tests))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        sys.exit(not result.wasSuccessful())
