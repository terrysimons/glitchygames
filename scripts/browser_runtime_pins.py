"""The pinned files a browser bundle serves instead of a CDN's: PyScript, Pyodide and its packages.

Every page of every game loads these from its own bundle (``pyscript/``), never from pyscript.net
or cdn.jsdelivr.net: those CDNs failed CI's browser load check on 2026-12-28 (PR #436, jobs 9214
and 9217), and a page that depends on one fails for players the same way. Each file has its
SHA-256 here, and ``scripts/build_browser_bundle.py`` refuses a file with other bytes, so a CDN
that changed a file cannot change what players run.

This file alone holds the pins, so CircleCI's cache of the fetched files is keyed on its checksum
(``.circleci/continue_config.yml``, ``restore-browser-build-caches``): change a pin and the key
changes (``tests/test_ci_config.py`` holds the key to this file).

Change the pins together. PyScript's release names the Pyodide it ships (``PYODIDE_VERSION``;
our pygame-ce wheel is built for it by ``build_pyodide_wheel.sh``), and the package files are
that Pyodide's own, as its ``pyodide-lock.json`` lists them.

Licences, read 2026-12-28 (none is AGPL): PyScript Apache-2.0 (browser/PYSCRIPT-LICENSE.txt);
Pyodide MPL-2.0 (browser/PYODIDE-LICENSE.txt); micropip MPL-2.0; numpy BSD-3-Clause with the
permissive licences its wheel lists; pydantic, pydantic_core, annotated-types, typing-inspection
and tomlkit MIT; typing_extensions PSF-2.0. Each wheel carries its own licence files in its
``.dist-info``.
"""

from __future__ import annotations

from typing import Final

# The PyScript release whose pinned Pyodide (314.0.3) our wheel is built for: change both together
PYSCRIPT_RELEASE: Final = '2026.7.3'
# The Pyodide that release ships (Python 3.14)
PYODIDE_VERSION: Final = '314.0.3'
# Where the release's own offline bundle is: PyScript's files and Pyodide's core, one zip
PYSCRIPT_OFFLINE_URL: Final = (
    'https://github.com/pyscript/pyscript/releases/download/'
    f'{PYSCRIPT_RELEASE}/offline_{PYSCRIPT_RELEASE}.zip'
)
# The folder in that zip holding PyScript's own files
PYSCRIPT_OFFLINE_FOLDER: Final = 'offline/pyscript/'
# The folders of a bundle holding them, which pyscript.toml and index.html name
PYSCRIPT_BUNDLE_FOLDER: Final = 'pyscript'
PYODIDE_FOLDER_NAME: Final = 'pyodide'

# Every script and style file of the release (not its source maps or MicroPython), each with its
# SHA-256. Checked identical to the files pyscript.net served for 2026.7.3 on 2026-12-28
PYSCRIPT_OWN_FILES: Final[dict[str, str]] = {
    'codemirror_commands-7WzQPAvy.js': (
        '1f7072baf2a2266fcc85efe990f33536ef89bdf138f90b731a9ae669a7b1ece3'
    ),
    'codemirror_lang-python-0Uzjxlfw.js': (
        '2d5c6975c8f5b5dcec10ce36607fdd895d352181e472cfba7866c48071c5993e'
    ),
    'codemirror_language-hp5FIdgW.js': (
        '773e4f72ac79ac80620529251dc02e3f8767165dda1d3271da4096c50d792070'
    ),
    'codemirror_state-bz5DyDhY.js': (
        '4f0a379a7e508fb4209b233cf8c6c88eb019b3da106a7033cbbab7676babe71e'
    ),
    'codemirror_view-B9awT57h.js': (
        '53822e203369582cab3bbf4d32771250e2570713c989004a23e1dcdcc91455b0'
    ),
    'codemirror-DEwTncU0.js': ('a5c8c15190535e58bc9b385e7d82f844ed439d28e9d152e55dd2e7d2c8222521'),
    'core-7nKZylPm.js': ('7bb1561bb740ef233e7045394ff9d3cb72a4a94f5a1a46a0fb8c6c8bcd50482f'),
    'core.js': ('9a8ed9c4af77fb19c706840a333f18e8ff3149d39813c43df328918fdad6f8a6'),
    'deprecations-manager-UP6tbwFz.js': (
        'd7ce34ecf05cfa3c1e8159172f4466eccc6f47bc2cbe7b216dcda19628007658'
    ),
    'donkey-e7O5G-23.js': ('6684b97aa9eb8dbcbcf1b69820be44d3a43d16cd716f6b937d33d01bbed08236'),
    'error-rn9rvhrW.js': ('343dec67fe0aea9e750a69c6be9d3edeb1c2f13bcb20e04b644156464b874552'),
    'index-Cy6nW9Aw.js': ('017a8b199ae5455c1d09e25b63f882c100134ae9d48f24dcfe39fb85a48531a3'),
    'mpy-BC-zLHrK.js': ('3475038aa475f4b635903a23de7c52be61fc76104e723f885c3e521fe5c6acc1'),
    'py-BEbxXN1X.js': ('49f7ebddc9e1b4c7a8be730127c2ab64a0b6113ed204213bd07b6fa858699cd2'),
    'py-editor-CkR6M58-.js': ('fc24c29ec51c9b392161ee872e4dac974c73baf2b25b8c81a44a0528b9d48996'),
    'py-game-Db5sMM1q.js': ('8963c2ee83840de2e2e8336da612223847d66fc240783ff9e477465a8e3d1d5c'),
    'py-terminal-DywECqks.js': ('300357ced7ca6dfeabf68a6c243a2e3a864c6d9a35758345b1e265aaaf9ec3f1'),
    'pyodide_graph-Ci-wK1d9.js': (
        '8a4b93ea9881d1e308596f8ae1717e190d79c37473048eb2e1cfe9e0ae793a0d'
    ),
    'service-worker.js': ('01ba4719c80b6fe911b091a7c05124b64eeece964e09c058ef8f9805daca546b'),
    'storage.js': ('ae1eb3b432f0903bb7bc9e42ceac1bb6e69dd7a65589f243a00c0f56bb8e9b0b'),
    'toml-Blg7Izee.js': ('6b8f6e0f3e142c82eaa322c2a90fec1b6ee4e2002ab4354f4e30d13128a6b950'),
    'toml-V4Savzlc.js': ('b8ddc7914a2d7b2e502ca841a5b92fdb9fc9a565bbd762cd3e0f32c60629178e'),
    'xterm_addon-fit-43qXDVCl.js': (
        '95629434adf6e1f7e78b271a85c8f4c46f48a2a0f12ef8bd1e0813e4fc5b687e'
    ),
    'xterm_addon-web-links-DVH-i-UR.js': (
        '8e49fe91f873fd921a020f94067998f3dc83c32c7d440209a51bf9190c1cc634'
    ),
    'xterm-Bdboj2r8.js': ('ff7b2d62466aa5b8f4d359f9ce73319554832a93b0591e94542fdb8fcb9e70aa'),
    'xterm-readline-BeF1Cf97.js': (
        '3d2d162e67e49173032e38bbeda95926250832a63d5023565fec33adb17c469f'
    ),
    'zip-DQom9hVx.js': ('1c66afa9c78e7001eb5a429ff672652df8f0b7eed3c1d76bfd0cc1cf6adff209'),
    'core.css': ('4a3d70ab34376a646ccfc1216cd79b9c31e80bc3816e2496d2d4d0136e811165'),
    'xterm.css': ('ccb44f3d091228247bfa4e82547eb60cd8e2186eaf85ae5a77031f4e826c8ba2'),
}

# Pyodide's core, from the same offline zip (its ``pyodide/`` folder), checked byte-identical to
# the files cdn.jsdelivr.net serves for Pyodide 314.0.3 on 2026-12-28
PYODIDE_CORE_FILES: Final[dict[str, str]] = {
    'pyodide-lock.json': ('c963d22858f6bcb8f41586a2142f03905ab370c88ea22a86a2736e95fac2a8f3'),
    'pyodide.asm.mjs': ('1a9775427ef6e8abaa7db88ece0515422d1886915ae5c9093776410c865dfd8d'),
    'pyodide.asm.wasm': ('e7f8fac36f8bf11085309cbc5c829b3ec3057c18bf1d73b05a6741612d63cdbf'),
    'pyodide.mjs': ('5cfc46f5dcbaf2a16f26e2363f441873eb424762609cc03db00d6a2ace4d00e5'),
    'python_stdlib.zip': ('444c770dfd75a32097fc0a7d5c1413fd3140601f49c3a1f2e9af0376fcd124b4'),
}

# Every file of the offline zip a bundle serves, by its path below ``PYSCRIPT_OFFLINE_FOLDER``
PYSCRIPT_FILES: Final[dict[str, str]] = {
    **PYSCRIPT_OWN_FILES,
    **{f'{PYODIDE_FOLDER_NAME}/{name}': sha256 for name, sha256 in PYODIDE_CORE_FILES.items()},
}

# The Pyodide packages the engine imports with what they need (numpy for surfarray and the synth;
# pydantic, pydantic_core, annotated-types, typing-extensions, typing-inspection) and micropip,
# which PyScript installs a page's own wheels with: the files Pyodide's pyodide-lock.json lists,
# each with the lock's SHA-256. Pyodide loads them from its own folder (the site's shared
# ``pyodide/``), where the build puts them. The build fetches them from this address; a page
# never does
PYODIDE_PACKAGE_URL: Final = f'https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/'
PYODIDE_PACKAGE_FILES: Final[dict[str, str]] = {
    'annotated_types-0.7.0-py3-none-any.whl': (
        '7beddfd593719e92d8d4d6c290a512ceff0f0879428417fced1384cf5417e8c4'
    ),
    'micropip-0.11.1-py3-none-any.whl': (
        '668cd1270f480ac9f93da4a2b4873a252743e4ad3da723d37a7e4c637c4f2314'
    ),
    'numpy-2.4.3-cp314-cp314-pyemscripten_2026_0_wasm32.whl': (
        '0cad9c1b91f0082e4f959bc0e0bf5835a2efbba6ab3b1e9d1fe6e7e564cca98e'
    ),
    'pydantic-2.12.5-py3-none-any.whl': (
        'f27dd6df3cbc35ce8fdc56571bcd431e724dbee4c48aef4012a33201bf737b68'
    ),
    'pydantic_core-2.41.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl': (
        'fad0d59f3602537b4b0342ba6f1a997062b991dffe40f74722cc2b69cb95b075'
    ),
    'typing_extensions-4.15.0-py3-none-any.whl': (
        '213fc049fb8bbea5f8369b06c7270cdddd634c2c000f721ce445e22473d66fd5'
    ),
    'typing_inspection-0.4.2-py3-none-any.whl': (
        'b9719c895b2b6123042043573cbd110c8712d508201dcb3126c378a6face49cb'
    ),
}
