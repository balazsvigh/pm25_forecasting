import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trace_pm25_weather_missingness import parser_check


class WeatherTraceTests(unittest.TestCase):
    def test_existing_parsers(self):
        for version in (4, 5, 6):
            with self.subTest(version=version):
                result = parser_check(Path(f'pm25_previous_runs_pipeline_qc_v{version}.py'))
                self.assertEqual(set(result['functions']),
                                 {'previous_hourly_names', 'parse_previous_response', 'add_wind_uv'})


if __name__ == '__main__':
    unittest.main()
