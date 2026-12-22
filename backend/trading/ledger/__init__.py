"""Account books, execution and reconciliation behind the trading service."""

import sys
from types import ModuleType


def _service(defaults: ModuleType) -> ModuleType:
    """Read replaceable collaborators on the original module at call time.

    Standalone imports use the defining module without importing the facade.
    """
    return sys.modules.get("trading.execution_service", defaults)
