# data/licences/coolprop

Licence texts that ship with CoolProp in the sidecar (T19; ADR-019 decision 1; docs/licences.md). Copied verbatim from the
CoolProp repository at tag v8.0.0 (commit ae81610, github.com/CoolProp/CoolProp, read with git on 2026-11-27):

- `CoolProp-8.0.0-LICENSE.txt`: `LICENSE` (MIT, Ian H. Bell and other CoolProp developers). The wheel's own licence file is
  copied too when the wheel carries one (tools/packaging/collect_licences.py).
- `miniz-3.1.1-LICENSE.txt`: `externals/miniz-3.1.1/LICENSE` (MIT, Rich Geldreich, RAD Game Tools, Valve), compiled into
  CoolProp's library.
- `incbin-UNLICENSE.txt`: `externals/incbin/UNLICENSE` (public domain dedication), compiled into CoolProp's library.

- `header-only-NOTICES.txt`: our own list of the header-only libraries CoolProp's build fetches (`cmake/dependencies.cmake` at v8.0.0) with
  the notices their licences ask of a binary distributor and where Eigen's source is:
  Eigen 5.0.1 (MPL-2.0), fmt 12.0.0 (MIT with an exception for embedded object code), nlohmann_json 3.12.0 (MIT), msgpack-c (BSL-1.0),
  valijson 1.0.6 (BSD-2-Clause), IF97 (MIT), REFPROP-headers (MIT), boost headers (BSL-1.0) and multicomplex (MIT by its README; the
  repository has no licence file). Licences read on 2026-12-23. The MPL-2.0 text ships as `standard/MPL-2.0.txt`.
