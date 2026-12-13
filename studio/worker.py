"""Run a single serial Forge consumer. Redis carries wakeups, never uploaded files."""

import os

import server
from celery import Celery
from celery.signals import worker_ready

app = Celery("studio", broker=os.environ["STUDIO_REDIS_URL"])
app.conf.update(
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
    task_publish_retry=False,
    broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 5},
)


@app.task
def drain():
    while server.process_next():
        pass


@worker_ready.connect
def startup(**kwargs):
    with server.db(True) as conn:
        server.recover(conn)
    drain.delay()
