# Let Django knows where the project's settings is.
import os, sys
import logging
import logging.handlers
from logging.config import dictConfig
from pathlib import Path
from django.db.utils import IntegrityError

FASTAPI_LOG_DIR = os.environ.get('FASTAPI_LOG_DIR', str(Path(__file__).resolve().parent / 'logs'))
FASTAPI_LOG_LEVEL = os.environ.get('FASTAPI_LOG_LEVEL', 'DEBUG')
# One level for the console and the file. The console used to be DEBUG
# whatever this said: production then logged every request's headers and
# every Neo4j query's text, a large share of FastAPI's CPU on a 2-vCPU box.
# DEBUG by default, so dev keeps its detail; production sets INFO.
LOG_LEVEL = getattr(logging, FASTAPI_LOG_LEVEL.upper(), None)
if not isinstance(LOG_LEVEL, int):
    LOG_LEVEL = logging.DEBUG

os.makedirs(FASTAPI_LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout
)

file_handler = logging.handlers.RotatingFileHandler(
    os.path.join(FASTAPI_LOG_DIR, "fastapi.log"),
    maxBytes=10 * 1024 * 1024,  # 10 MB
    backupCount=5,
)
file_handler.setLevel(LOG_LEVEL)
file_handler.setFormatter(logging.Formatter(
    "%(levelname)s %(asctime)s %(name)s %(funcName)s %(process)d %(thread)d %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
))
logging.getLogger().addHandler(file_handler)

logging.getLogger("django.db.backends").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')

from django.apps import apps
# Load the needed apps
apps.populate(installed_apps=[
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sites',
    'accounts',
    'directory',
    'easy_thumbnails',
    'access',
    'addressbook',
    'workforce',
    'facility',
    'nlp',
    'auditor',
    'mailer',
    'messaging',
    'opengraph',
])
# Make sure the above apps were loaded
apps.check_apps_ready()
apps.check_models_ready()

from fastapi import FastAPI, Request, Cookie
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from api.routers import organization, organization_types, effector_types, facilities, communes, departments, places, entries, effectors, auth, phones, monkeys, emails, websites, payment_methods, third_party_payers, conventions, appointment, schedule, fullentries, tags, allentries, socialmedia, situations, situation_tree, needs, conditions, concerns, invitees, users, avatar, batch_emails, batch_invitees, association, organization_role, membership_category, public_facilities, carehomes, listmonk_export, directories, directory, effector_type_labels, admin_entries, clone, email_templates, email_images, entry_slugs, quality, entry_credits, entry_type, mail_events, mail_checks, invitation_settings, opengraph, sitemap_entries, altcha, messages, site_settings, personal_inboxes, me
from django.conf import settings
from fastapi_nextauth_jwt.exceptions import MissingTokenError

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app):
    # After uvicorn installed its signal handlers: lets long-lived responses
    # (the invitations' event stream) end when the server is asked to stop.
    from api import stopping
    from api.neo4j_drivers import close_drivers
    stopping.install()
    yield
    await close_drivers()


app = FastAPI(lifespan=lifespan, redirect_slashes=False)

origins = settings.CORS_ALLOWED_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from api.db_connections import CloseOldConnectionsMiddleware
app.add_middleware(CloseOldConnectionsMiddleware)

from api.neo4j_drivers import Neo4jDriversMiddleware
app.add_middleware(Neo4jDriversMiddleware)

app.include_router(organization.router)
app.include_router(organization_types.router)
app.include_router(effector_types.router)
app.include_router(facilities.router)
app.include_router(communes.router)
app.include_router(departments.router)
app.include_router(places.router)
app.include_router(entries.router)
app.include_router(effectors.router)
app.include_router(auth.router)
app.include_router(phones.router)
app.include_router(monkeys.router)
app.include_router(emails.router)
app.include_router(websites.router)
app.include_router(payment_methods.router)
app.include_router(third_party_payers.router)
app.include_router(conventions.router)
app.include_router(appointment.router)
app.include_router(schedule.router)
app.include_router(fullentries.router)
app.include_router(tags.router)
app.include_router(allentries.router)
app.include_router(socialmedia.router)
app.include_router(situations.router)
app.include_router(situation_tree.router)
app.include_router(needs.router)
app.include_router(conditions.router)
app.include_router(concerns.router)
app.include_router(invitees.router)
app.include_router(users.router)
app.include_router(avatar.router)
app.include_router(batch_emails.router)
app.include_router(batch_invitees.router)
app.include_router(association.router)
app.include_router(directories.router)
app.include_router(directory.router)
app.include_router(effector_type_labels.router)
app.include_router(opengraph.router)
app.include_router(admin_entries.router)
app.include_router(clone.router)
app.include_router(organization_role.router)
app.include_router(membership_category.router)
app.include_router(public_facilities.router)
app.include_router(sitemap_entries.router)
app.include_router(altcha.router)
app.include_router(messages.router)
app.include_router(site_settings.router)
app.include_router(personal_inboxes.router)
app.include_router(me.router)
app.include_router(carehomes.router)
app.include_router(listmonk_export.router)
app.include_router(email_templates.router)
app.include_router(email_images.router)
app.include_router(entry_slugs.router)
app.include_router(quality.router)
app.include_router(entry_credits.router)
app.include_router(entry_type.router)
app.include_router(mail_events.router)
app.include_router(mail_checks.router)
app.include_router(invitation_settings.router)

API_VERSION=2

@app.get("/")
async def root():
    return {"message": "Hello World"}

@app.exception_handler(MissingTokenError)
async def unicorn_exception_handler(request: Request, exc: MissingTokenError):
    return JSONResponse(
        status_code=401,
        content={"message": "Oops! We couldn't find a cookie with a proper JWT token. Authenticate first."},
    )

@app.exception_handler(IntegrityError)
async def postgres_integrity_exception_handler(request: Request, exc: IntegrityError):
    logger.debug(f"{exc.args=}")
    return JSONResponse(
        status_code=409,
        content={"message": f"Oops! {exc.args[1]}"},
    )
