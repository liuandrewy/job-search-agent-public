"""Discover companies with Greenhouse, Lever, or Ashby job boards."""
import requests
from src.storage.supabase_client import get_client

# Big list of potential Austin/Remote tech companies
POTENTIAL_COMPANIES = [
    # Major Tech
    'dell', 'indeed', 'oracle', 'ibm', 'apple', 'google', 'meta', 'amazon', 'microsoft',
    'samsung', 'tesla', 'spacex', 'nvidia', 'amd', 'intel', 'qualcomm', 'broadcom',
    # Austin-based
    'vrbo', 'homeaway', 'expedia', 'yeti', 'bumble', 'match', 'whole-foods',
    'solarwinds', 'spiceworks', 'bazaarvoice', 'sailpoint', 'procore',
    'opcity', 'homeward', 'offerpad', 'opendoor', 'redfin', 'compass', 'zillow',
    # Fintech
    'stripe', 'square', 'paypal', 'affirm', 'klarna', 'afterpay', 'sezzle',
    'plaid', 'mx', 'robinhood', 'wealthfront', 'betterment', 'acorns', 'sofi', 'chime',
    'coinbase', 'kraken', 'gemini', 'chainalysis', 'fireblocks', 'anchorage',
    'brex', 'ramp', 'mercury', 'carta', 'pilot', 'bench', 'bill', 'tipalti',
    # HR/People
    'gusto', 'rippling', 'deel', 'remote', 'oyster', 'justworks', 'namely', 'bamboohr',
    'lattice', 'cultureamp', '15five', 'betterworks', 'leapsome', 'workday',
    'greenhouse', 'lever', 'ashby', 'workable', 'jazz', 'icims', 'smartrecruiters',
    'gem', 'seekout', 'beamery', 'phenom', 'eightfold', 'hirevue', 'codility',
    # Sales/Marketing
    'hubspot', 'salesforce', 'marketo', 'mailchimp', 'klaviyo', 'attentive', 'postscript',
    'gong', 'chorus', 'clari', 'outreach', 'salesloft', 'apollo', 'zoominfo',
    'drift', 'intercom', 'qualified', 'chilipiper', 'demandbase', '6sense',
    'segment', 'amplitude', 'mixpanel', 'heap', 'fullstory', 'pendo', 'walkme',
    # Dev Tools
    'github', 'gitlab', 'bitbucket', 'sourcegraph', 'snyk', 'sonarqube', 'codecov',
    'datadog', 'newrelic', 'dynatrace', 'splunk', 'elastic', 'grafana',
    'sentry', 'bugsnag', 'rollbar', 'logrocket', 'launchdarkly', 'split', 'optimizely',
    'vercel', 'netlify', 'render', 'railway', 'heroku', 'digitalocean',
    'hashicorp', 'pulumi', 'docker', 'kubernetes', 'rancher', 'redhat',
    'circleci', 'jenkins', 'travisci', 'drone', 'buildkite', 'semaphore',
    'jfrog', 'sonatype', 'codefresh', 'harness', 'launchdarkly', 'flagsmith',
    # Collaboration
    'slack', 'zoom', 'discord', 'notion', 'figma', 'canva', 'miro', 'lucid',
    'asana', 'monday', 'clickup', 'linear', 'height', 'shortcut', 'clubhouse',
    'airtable', 'coda', 'roam', 'obsidian', 'craft', 'mem',
    'loom', 'vidyard', 'calendly', 'doodle', 'cal', 'savvycal',
    'dropbox', 'box', 'google', 'onedrive', 'egnyte',
    # E-commerce
    'shopify', 'bigcommerce', 'woocommerce', 'squarespace', 'wix', 'webflow',
    'faire', 'handshake', 'toast', 'square', 'clover', 'lightspeed',
    'shippo', 'shipstation', 'easypost', 'stamps', 'pitneybowes',
    'returnly', 'loop', 'narvar', 'aftership', 'route',
    # Logistics
    'flexport', 'convoy', 'loadsmart', 'transfix', 'project44', 'fourkites',
    'uber', 'lyft', 'doordash', 'instacart', 'gopuff', 'getir',
    'samsara', 'motive', 'keeptruckin', 'platform-science',
    # Healthcare
    'veeva', 'medidata', 'flatiron', 'tempus', 'grail', 'guardant',
    'oscar', 'clover-health', 'devoted', 'alignment', 'bright', 'cityblock',
    'ro', 'hims', 'nurx', 'cerebral', 'lyra', 'spring', 'ginger', 'headspace', 'calm',
    # Security
    'crowdstrike', 'sentinelone', 'paloalto', 'fortinet', 'zscaler', 'cloudflare',
    'okta', 'auth0', 'onelogin', 'ping', 'forgerock', 'beyondtrust',
    'snyk', 'veracode', 'checkmarx', 'sonarqube', 'whitesource', 'blackduck',
    'wiz', 'orca', 'lacework', 'aqua', 'sysdig', 'prisma',
    # AI/ML
    'openai', 'anthropic', 'cohere', 'huggingface', 'stability', 'runway', 'jasper',
    'scale', 'labelbox', 'snorkel', 'weights-biases', 'neptune', 'comet', 'mlflow',
    'databricks', 'datarobot', 'h2o', 'c3ai', 'palantir', 'anduril',
    # Data
    'snowflake', 'databricks', 'dbt-labs', 'fivetran', 'airbyte', 'stitch',
    'looker', 'tableau', 'mode', 'sisense', 'domo', 'thoughtspot', 'metabase',
    'monte-carlo', 'bigeye', 'datafold', 'great-expectations', 'soda',
    # Infrastructure
    'aws', 'gcp', 'azure', 'oracle-cloud', 'ibm-cloud', 'alibaba-cloud',
    'mongodb', 'cockroach', 'planetscale', 'neon', 'supabase', 'fauna', 'couchbase',
    'redis', 'memcached', 'aerospike', 'scylla', 'cassandra', 'yugabyte',
    'kafka', 'confluent', 'redpanda', 'pulsar', 'rabbitmq', 'activemq',
    # Communication
    'twilio', 'vonage', 'bandwidth', 'sinch', 'plivo', 'messagebird', 'telnyx',
    'sendgrid', 'mailgun', 'postmark', 'sparkpost', 'mailjet', 'sendinblue',
    # Content
    'contentful', 'sanity', 'strapi', 'prismic', 'storyblok', 'butter', 'ghost',
    'wordpress', 'webflow', 'squarespace', 'wix', 'framer', 'editor-x',
    # Media
    'spotify', 'soundcloud', 'pandora', 'tidal', 'audiomack',
    'netflix', 'hulu', 'disney', 'hbomax', 'paramount', 'peacock',
    'twitch', 'youtube', 'tiktok', 'snap', 'pinterest', 'reddit',
    # Gaming
    'unity', 'epic', 'roblox', 'niantic', 'zynga', 'supercell', 'scopely', 'kabam',
    # More Austin / Texas
    'planview', 'upland', 'vista-equity', 'thoma-bravo', 'general-atlantic',
    'main-street', 'aceable', 'bumble', 'match-group', 'homeward', 'opcity',
    'icon', 'icon-build', 'icon3d', 'apptronik', 'sarcos', 'diligent',
    'alkami', 'q2', 'kasasa', 'mitek', 'i2c', 'marqeta', 'galileo',
]

def check_greenhouse(token):
    try:
        r = requests.get(f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs', timeout=5)
        if r.status_code == 200:
            return len(r.json().get('jobs', []))
    except: pass
    return 0

def check_lever(token):
    try:
        r = requests.get(f'https://api.lever.co/v0/postings/{token}', timeout=5)
        if r.status_code == 200:
            data = r.json()
            return len(data) if isinstance(data, list) else 0
    except: pass
    return 0

def check_ashby(token):
    try:
        r = requests.get(f'https://api.ashbyhq.com/posting-api/job-board/{token}', timeout=5)
        if r.status_code == 200:
            return len(r.json().get('jobs', []))
    except: pass
    return 0

def main():
    # Get existing companies
    client = get_client()
    existing = client.table('companies').select('ats_provider, ats_token').execute()
    existing_set = set((c['ats_provider'], c['ats_token'].lower()) for c in existing.data)
    print(f'Existing companies: {len(existing_set)}')

    # Check all potential companies
    found = []
    checked = set()

    for token in POTENTIAL_COMPANIES:
        t = token.lower().replace(' ', '-').replace('_', '-')
        if t in checked:
            continue
        checked.add(t)

        # Skip if already exists
        if ('greenhouse', t) in existing_set or ('lever', t) in existing_set or ('ashby', t) in existing_set:
            continue

        jobs = check_greenhouse(t)
        if jobs > 0:
            found.append(('greenhouse', t, jobs))
            print(f'[GH] {t}: {jobs} jobs')
            continue

        jobs = check_lever(t)
        if jobs > 0:
            found.append(('lever', t, jobs))
            print(f'[LV] {t}: {jobs} jobs')
            continue

        jobs = check_ashby(t)
        if jobs > 0:
            found.append(('ashby', t, jobs))
            print(f'[AS] {t}: {jobs} jobs')

    print(f'\n=== Found {len(found)} new companies ===\n')

    # Add to database
    added = 0
    for ats, token, jobs in found:
        try:
            client.table('companies').insert({
                'name': token.replace('-', ' ').title(),
                'ats_provider': ats,
                'ats_token': token,
                'is_active': True
            }).execute()
            added += 1
            print(f'Added: {token} ({ats})')
        except Exception as e:
            print(f'Skip {token}: {e}')

    print(f'\nAdded {added} new companies')

    # Final count
    total = client.table('companies').select('id', count='exact').eq('is_active', True).execute()
    print(f'Total active companies: {total.count}')

if __name__ == '__main__':
    main()
