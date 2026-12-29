"""
Container Health Check
======================
Exits 0 if the web app responds, 1 otherwise.

Tries HTTPS first, then HTTP, because the app falls back to
HTTP when USE_SSL is false or no certificate can be created.
"""

import os
import ssl
import sys
import urllib.request


def main():
    port = os.environ.get('FLASK_PORT', '5000')

    # The certificate is self-signed and this only talks to
    # localhost, so skip verification.
    context = ssl._create_unverified_context()

    errors = []
    for scheme in ('https', 'http'):
        url = f'{scheme}://localhost:{port}/auth/login'
        try:
            with urllib.request.urlopen(
                url, timeout=4, context=context
            ):
                return 0
        except Exception as e:
            errors.append(f'{url}: {e}')

    print('; '.join(errors))
    return 1


if __name__ == '__main__':
    sys.exit(main())
