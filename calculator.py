"""Legacy checkout-only entry point. Installed users should import faridasadov_calculator."""

from faridasadov_calculator import *  # noqa: F403
from faridasadov_calculator import __all__, __version__, main  # noqa: F401

if __name__ == "__main__":
    main()
