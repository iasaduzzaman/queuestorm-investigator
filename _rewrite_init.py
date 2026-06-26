import pathlib
p = pathlib.Path(r'e:\sust\queuestorm-investigator\app\__init__.py')
content = '''"""QueueStorm Investigator package."""

__version__ = "0.1.0"
'''
p.write_text(content, encoding='utf-8')
print('written', p.stat().st_size, 'bytes')
print('---')
print(p.read_text(encoding='utf-8'))
