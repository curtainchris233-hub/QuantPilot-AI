"""Deployment control, formal signals and virtual paper execution."""

import sys
from types import ModuleType


def _runner(defaults: ModuleType) -> ModuleType:
    """Read replaceable collaborators on the original module at call time.

    Standalone imports use the defining module without importing the facade.
    """
    return sys.modules.get("engine.deployments.deployment_runner", defaults)
