import os
import tempfile

# одна временная папка данных на весь прогон тестов, до импорта сервера
os.environ['TYNYS_NO_SCHEDULER'] = '1'
os.environ['TYNYS_NO_ENV_FILE'] = '1'  # локальные ключи разработчика в тесты не попадают
os.environ.setdefault('TYNYS_DOCTOR_CODES', 'TEST-DOC-1')
os.environ.setdefault('TYNYS_DATA_DIR', tempfile.mkdtemp(prefix='tynys-test-'))
