# celery_app.py — intentionally empty.
#
# Celery and Redis have been removed from this project.
# Background tasks are handled by FastAPI's built-in BackgroundTasks,
# which runs work in the same process after the HTTP response is sent.
# This requires no broker, no worker process, and no Redis server,
# making single-EC2 deployment straightforward.
