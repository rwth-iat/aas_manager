# -*- mode: python ; coding: utf-8 -*-


a = Analysis(['main.py'],
             binaries=[],
             datas=[
                ('LICENSE', '.'),
                ('pyproject.toml', '.'),
                ('aas_editor/icons', 'aas_editor/icons'),
                ('aas_editor/schemas', 'aas_editor/schemas'),
                ('aas_editor/themes', 'aas_editor/themes'),
                ('aas_editor/submodel_templates', 'aas_editor/submodel_templates'),
             ],
             hiddenimports=[],
             hookspath=[],
             hooksconfig={},
             runtime_hooks=[],
             # langchain-google-vertexai requires pyarrow (105 MB) for paths we never use
             excludes=["pyarrow"],
             noarchive=False)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(pyz,
          a.scripts,
          [],
          exclude_binaries=True,
          name='AAS_Manager',
          debug=False,
          bootloader_ignore_signals=False,
          strip=False,
          upx=True,
          console=False,
          disable_windowed_traceback=False,
          target_arch=None,
          codesign_identity=None,
          entitlements_file=None,
          icon='aas_editor\\icons\\logo.ico' )
coll = COLLECT(exe,
               a.binaries,
               a.zipfiles,
               a.datas,
               strip=False,
               upx=True,
               upx_exclude=[],
               name='AAS_Manager')
