"""Constants shared between the web service and its render worker.

This module exists so that the Flask app and the worker process can share
names without importing each other: the app must not preload the worker
(Python then executes it a second time through ``python -m`` and warns about
it), and the worker must not import the app's Flask machinery. Keep this
module free of imports. Importing it still runs the package ``__init__``;
only the worker and the renderer chain must stay out of it.
"""

#: Environment variable through which the Flask parent hands its worker the
#: per-job temporary directory. The parent owns the directory and deletes it,
#: even after it killed a timed-out worker, because a killed process cannot
#: run its own cleanup. The approved-metadata file of the render lands there.
JOB_TEMP_DIR_ENV = "WEASYPRINT_JOB_TEMP_DIR"
