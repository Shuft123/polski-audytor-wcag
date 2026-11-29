"""`python -m audytor.ai FOLDER...` – ocena altów migawek;
`python -m audytor.ai ewaluacja PLIK.jsonl` – ewaluacja; `python -m audytor.ai sprawdz` – test połączenia z modelem."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "ewaluacja":
    from .ewaluacja import main

    sys.exit(main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "sprawdz":
    from .sprawdz import main

    sys.exit(main(sys.argv[2:]))

from .cli import main

sys.exit(main())
