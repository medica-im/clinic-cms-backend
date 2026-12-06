import uuid
import neomodel
import logging
from asgiref.sync import async_to_sync
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand, CommandError
from directory.creation import DirectoryExists, OwnerNotFound, create_directory
from directory.models.graph import Directory, Entry

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = (
        'Create a Directory node on neo4j and connect it to its Entry owner. '
        'With --site, create the whole directory: node, Directory, Setting and '
        'InputField rows, owned by the site\'s organization unless --owner says otherwise.'
    )

    def warn(self, message):
        self.stdout.write(
            self.style.WARNING(message)
        )

    def add_arguments(self, parser):
        parser.add_argument('name', type=str)
        parser.add_argument('--owner', type=str, help="uid of Entry")
        parser.add_argument('--site', type=str, help="domain of the Site: creates the whole directory")
        parser.add_argument('--display-name', type=str)
        parser.add_argument('--presentation', type=str, default='')
        parser.add_argument('--title', type=str)
        parser.add_argument('--card-address', type=str, choices=['link', 'address'])

    def handle(self, *args, **options):
        dir_name=options['name']
        owner_uid=options['owner']
        if not dir_name:
            raise ValueError("Directory name cannot be empty")
        if options['site']:
            return self.create_whole(dir_name, options)
        try:
            node = Directory.nodes.get(name=dir_name)
        except neomodel.DoesNotExist:
            node = Directory(name=dir_name)
            node.save()
        if owner_uid:
            owner_uid = uuid.UUID(owner_uid).hex
            try:
                owner = Entry.nodes.get(uid=owner_uid)
            except neomodel.DoesNotExist as e:
                self.warn(f'{e}')
                raise e
            node.owner.connect(owner)
        self.warn(
            f'new Directory node: {node} owned by {node.owner.all()}'
        )
    def create_whole(self, dir_name, options):
        if not options['display_name']:
            raise CommandError('--display-name is required with --site')
        try:
            site = Site.objects.get(domain=options['site'])
        except Site.DoesNotExist:
            raise CommandError(f"No Site with domain {options['site']}")
        owner = uuid.UUID(options['owner']).hex if options['owner'] else None
        try:
            directory = async_to_sync(create_directory)(
                site,
                dir_name,
                options['display_name'],
                presentation=options['presentation'],
                owner_uid=owner,
                card_address=options['card_address'],
                title=options['title'],
            )
        except DirectoryExists:
            raise CommandError(f'Directory {dir_name} already exists')
        except OwnerNotFound as e:
            raise CommandError(f'No owner: {e}. Give --owner, or give the site an active organization with an entry.')
        self.stdout.write(self.style.SUCCESS(f'Created {directory} on {site.domain}'))
