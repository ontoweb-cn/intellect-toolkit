# Intellect plugins package (intellect-toolkit).
#
# `plugins.web` / `plugins.browser` live here, while the agent repo keeps the
# built-in plugin families under the same top-level name ``plugins``.  Both
# copies must coexist on ``sys.path``, so this file declares a pkgutil-style
# namespace: whichever copy is imported first extends ``__path__`` with the
# other one instead of shadowing it.
from pkgutil import extend_path

__path__ = extend_path(__path__, __name__)
