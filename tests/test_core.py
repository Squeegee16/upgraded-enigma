"""Grid squares, GPS sentences, and the health check."""

import http.server
import threading

import pytest

import healthcheck
from devices.grid_square import grid_to_latlon, latlon_to_grid
from devices.nmea_parser import NMEAParser


@pytest.mark.parametrize('lat, lon, grid', [
    (41.7147, -72.7272, 'FN31pr'),      # W1AW
    (45.4215, -75.6972, 'FN25dk'),      # Ottawa
    (-33.8688, 151.2093, 'QF56od'),     # Sydney
])
def test_grid_square(lat, lon, grid):
    assert latlon_to_grid(lat, lon).lower() == grid.lower()
    back = grid_to_latlon(grid)
    assert back[0] == pytest.approx(lat, abs=0.03)
    assert back[1] == pytest.approx(lon, abs=0.05)


def sentence(body):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f'${body}*{checksum:02X}'


def test_gps_position():
    parser = NMEAParser()
    parser.parse(sentence(
        'GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,,M,,'))
    state = parser.get_state()
    assert parser.has_fix()
    assert state['latitude'] == pytest.approx(48.1173, abs=1e-4)
    assert state['longitude'] == pytest.approx(11.5167, abs=1e-4)


def test_gps_rejects_a_bad_checksum():
    parser = NMEAParser()
    parser.parse(
        '$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,5,M,,M,,*00')
    assert not parser.has_fix()


def test_healthcheck(monkeypatch):
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('localhost', 0), Page)
    monkeypatch.setenv('FLASK_PORT', str(server.server_port))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert healthcheck.main() == 0

    server.shutdown()
    server.server_close()
    assert healthcheck.main() == 1
