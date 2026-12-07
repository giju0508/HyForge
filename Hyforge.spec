# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_all, get_package_paths

datas = [('hyforge_logo.ico', '.'), ('hyforge_logo.png', '.'),
         ('docs/propellant_sources.md', 'docs'),
         ('docs/ui_workspace.md', 'docs'),
         ('docs/automatic_flow.md', 'docs'),
         ('docs/nozzle_sizing.md', 'docs'),
         ('docs/oxidizer_sources.md', 'docs'),
         ('CHANGELOG.md', '.'),
         ('docs/changes_2026-09-18.md', 'docs'), ('README.md', '.')]
datas += [('docs/changes_2026-09-21.md', 'docs')]
binaries = []
hiddenimports = []

def keep_runtime_submodule(name):
    excluded_fragments = (
        '.tests',
        '.testing',
        '.examples',
        '.sphinxext',
        '.conftest',
    )
    return not any(fragment in name for fragment in excluded_fragments)

for package in ('rocketcea', 'matplotlib', 'numpy', 'pandas', 'scipy'):
    tmp_ret = collect_all(
        package,
        include_py_files=False,
        filter_submodules=keep_runtime_submodule,
    )
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

_, rocketcea_dir = get_package_paths('rocketcea')
datas += [(os.path.join(rocketcea_dir, '_version.py'), 'rocketcea')]


hiddenimports += [
    'matplotlib.backends.backend_tkagg',
    'scipy.integrate',
    'scipy.optimize',
]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'hypothesis',
        'numpydoc',
        'pytest',
        'sklearn',
        'torch',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    name='HyForge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    exclude_binaries=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['hyforge_logo.ico'],
    version='packaging/windows_version_info.txt',
    contents_directory='_internal',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='HyForge',
)
