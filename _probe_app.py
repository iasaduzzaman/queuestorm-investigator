import sys
sys.path.insert(0, r'e:\sust\queuestorm-investigator')
import app
print('file:', app.__file__)
print('has __version__:', hasattr(app, '__version__'))
print('version:', getattr(app, '__version__', None))
