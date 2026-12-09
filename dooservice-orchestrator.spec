# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ['src/dooservice_orchestrator/__main__.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('src/dooservice_orchestrator/locales', 'dooservice_orchestrator/locales'),
        ('src/dooservice_orchestrator/modules/notifications/templates', 'dooservice_orchestrator/modules/notifications/templates'),
    ],
    hiddenimports=[
        # uvicorn picks its event loop and HTTP parser at run time, which the analysis
        # cannot see; without these it falls back to the slower ones without a word.
        'uvloop',
        'httptools',
        # ── Orchestrator ─────────────────────────────────────────────────
        *collect_submodules('dooservice_orchestrator', filter=lambda name: not name.startswith('dooservice_orchestrator.testing')),
        *collect_submodules('dooservice_kernel'),
        # ── Protocol + Transport ─────────────────────────────────────────
        'dooservice_protocol',
        'dooservice_transport',
        'dooservice_transport.orchestrator',
        'dooservice_transport.agent',
        'dooservice_transport.subjects',
        'dooservice_transport.protocol',
        'dooservice_transport.protocol.messages',
        # ── CLI ──────────────────────────────────────────────────────────
        'cyclopts',
        'attrs',
        'docstring_parser',
        'rich',
        'rich.console',
        'rich_rst',
        'markdown_it',
        'mdurl',
        'pygments',
        'pygments.lexers',
        'pygments.formatters',
        # ── FastAPI + Uvicorn ────────────────────────────────────────────
        'fastapi',
        'fastapi.middleware',
        'fastapi.middleware.cors',
        'uvicorn',
        'uvicorn.main',
        'uvicorn.config',
        'uvicorn.loops',
        'uvicorn.loops.asyncio',
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'starlette',
        'starlette.middleware',
        'starlette.middleware.sessions',
        # ── ORM ──────────────────────────────────────────────────────────
        'tortoise',
        'tortoise.backends',
        'tortoise.backends.sqlite',
        'tortoise.backends.sqlite.client',
        'tortoise.backends.sqlite.executor',
        'tortoise.contrib',
        'tortoise.contrib.fastapi',
        'aiosqlite',
        # Postgres, picked by the URL scheme at run time (the `postgres` extra, docs/SCALING.md).
        'tortoise.backends.base_postgres',
        'tortoise.backends.base_postgres.client',
        'tortoise.backends.base_postgres.executor',
        'tortoise.backends.asyncpg',
        'tortoise.backends.asyncpg.client',
        'tortoise.backends.asyncpg.executor',
        *collect_submodules('asyncpg'),
        # ── Auth ─────────────────────────────────────────────────────────
        'bcrypt',
        'authlib',
        'authlib.integrations',
        'authlib.integrations.httpx_client',
        'authlib.integrations.starlette_client',
        'jwt',
        'jwt.algorithms',
        'itsdangerous',
        'nacl',
        'nacl.secret',
        'nacl.public',
        # ── HTTP ─────────────────────────────────────────────────────────
        'httpx',
        'httpcore',
        'h11',
        'anyio',
        'anyio._backends',
        'anyio._backends._asyncio',
        'sniffio',
        # ── NATS ─────────────────────────────────────────────────────────
        'nats',
        'nats.aio',
        'nats.aio.client',
        'nats.js',
        'nats.js.client',
        # ── APScheduler ──────────────────────────────────────────────────
        'apscheduler',
        'apscheduler.schedulers',
        'apscheduler.schedulers.asyncio',
        # ── Serialization ────────────────────────────────────────────────
        'msgspec',
        'msgspec.json',
        'pydantic',
        'pydantic.v1',
        # ── Stdlib ───────────────────────────────────────────────────────
        'asyncio',
        'sqlite3',
        'tomllib',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'unittest', 'tkinter', 'matplotlib', 'numpy'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# A folder rather than one file: a one-file binary unpacks itself into /tmp on every start
# (108 MB written and seconds lost per restart); a folder starts in place.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='dooservice-orchestrator',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='dooservice-orchestrator',
)
