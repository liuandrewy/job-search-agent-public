# Tech Spec: Job Funnel CRM

**Version:** 1.0
**Date:** 2026-02-04
**Status:** Draft

## Overview

A lightweight CRM layer on top of the existing job discovery pipeline. Tracks application progress from discovery through offer/rejection, integrates with Gmail for automatic status detection, and provides a pipeline view for managing the job search funnel.

## Data Model

### 1. `applications` Table

Tracks each job application through the funnel.

```sql
CREATE TABLE applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,

    -- Stage tracking
    stage TEXT NOT NULL DEFAULT 'discovered',
    stage_updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Application details
    applied_at TIMESTAMPTZ,
    applied_via TEXT,  -- 'direct', 'linkedin', 'referral', 'recruiter'
    resume_version TEXT,
    cover_letter_used BOOLEAN DEFAULT FALSE,

    -- Contact info
    recruiter_name TEXT,
    recruiter_email TEXT,
    hiring_manager_name TEXT,
    hiring_manager_email TEXT,
    referral_contact TEXT,

    -- Interview tracking
    next_interview_at TIMESTAMPTZ,
    interview_round INTEGER,

    -- Outcome
    outcome TEXT,  -- 'offer', 'rejected', 'withdrew', 'ghosted'
    outcome_at TIMESTAMPTZ,
    offer_amount TEXT,
    rejection_reason TEXT,

    -- Notes
    notes TEXT,

    -- Timestamps
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT valid_stage CHECK (stage IN (
        'discovered', 'interested', 'applied', 'screening',
        'interviewing', 'offer', 'rejected', 'withdrew', 'archived'
    )),
    CONSTRAINT valid_outcome CHECK (outcome IS NULL OR outcome IN (
        'offer', 'rejected', 'withdrew', 'ghosted'
    )),
    CONSTRAINT valid_applied_via CHECK (applied_via IS NULL OR applied_via IN (
        'direct', 'linkedin', 'referral', 'recruiter', 'other'
    ))
);

-- Indexes
CREATE INDEX idx_applications_job_id ON applications(job_id);
CREATE INDEX idx_applications_stage ON applications(stage);
CREATE INDEX idx_applications_stage_updated ON applications(stage_updated_at DESC);
CREATE INDEX idx_applications_next_interview ON applications(next_interview_at) WHERE next_interview_at IS NOT NULL;

-- Unique constraint: one application per job
CREATE UNIQUE INDEX idx_applications_job_unique ON applications(job_id);
```

### 2. `activity_log` Table

Immutable log of all application events for timeline display.

```sql
CREATE TABLE activity_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    application_id UUID NOT NULL REFERENCES applications(id) ON DELETE CASCADE,

    -- Event details
    event_type TEXT NOT NULL,
    event_data JSONB DEFAULT '{}',

    -- Source tracking
    source TEXT NOT NULL DEFAULT 'manual',  -- 'manual', 'gmail', 'system'
    gmail_message_id TEXT,  -- If from Gmail sync

    -- Timestamps
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT valid_event_type CHECK (event_type IN (
        'stage_change', 'note_added', 'interview_scheduled',
        'email_received', 'email_sent', 'contact_added',
        'document_attached', 'reminder_set', 'outcome_recorded'
    )),
    CONSTRAINT valid_source CHECK (source IN ('manual', 'gmail', 'system'))
);

-- Indexes
CREATE INDEX idx_activity_log_application ON activity_log(application_id);
CREATE INDEX idx_activity_log_occurred ON activity_log(occurred_at DESC);
CREATE INDEX idx_activity_log_gmail_msg ON activity_log(gmail_message_id) WHERE gmail_message_id IS NOT NULL;
```

### 3. `gmail_sync_state` Table

Tracks Gmail sync progress to enable incremental syncing.

```sql
CREATE TABLE gmail_sync_state (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'default',  -- For future multi-user support

    -- OAuth tokens (encrypted in production)
    access_token TEXT,
    refresh_token TEXT,
    token_expiry TIMESTAMPTZ,

    -- Sync state
    last_history_id TEXT,  -- Gmail history ID for incremental sync
    last_sync_at TIMESTAMPTZ,
    last_sync_status TEXT,  -- 'success', 'partial', 'error'
    last_sync_error TEXT,

    -- Stats
    emails_processed INTEGER DEFAULT 0,
    matches_found INTEGER DEFAULT 0,

    -- Timestamps
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT valid_sync_status CHECK (last_sync_status IS NULL OR last_sync_status IN (
        'success', 'partial', 'error'
    ))
);

-- Single row for now (default user)
CREATE UNIQUE INDEX idx_gmail_sync_user ON gmail_sync_state(user_id);
```

### 4. Schema Migration

Add to existing `jobs` table:

```sql
-- Add application tracking to jobs table
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS has_application BOOLEAN DEFAULT FALSE;

-- Trigger to sync has_application flag
CREATE OR REPLACE FUNCTION sync_job_application_flag()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE jobs SET has_application = TRUE WHERE id = NEW.job_id;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE jobs SET has_application = FALSE WHERE id = OLD.job_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_sync_job_application
AFTER INSERT OR DELETE ON applications
FOR EACH ROW EXECUTE FUNCTION sync_job_application_flag();
```

## Application Stages

### Stage Definitions

| Stage | Description | Entry Criteria |
|-------|-------------|----------------|
| `discovered` | Job found by pipeline | Auto on job creation |
| `interested` | Marked for follow-up | Manual mark |
| `applied` | Application submitted | Manual or Gmail detection |
| `screening` | Recruiter screen scheduled/completed | Manual or Gmail detection |
| `interviewing` | In interview process | Manual or Gmail detection |
| `offer` | Received offer | Manual or Gmail detection |
| `rejected` | Application rejected | Manual or Gmail detection |
| `withdrew` | User withdrew application | Manual action |
| `archived` | No longer active, hidden from default view | Manual action |

### Stage Transitions

```
discovered ─┬─> interested ─┬─> applied ─┬─> screening ─┬─> interviewing ─┬─> offer
            │               │            │              │                 │
            │               │            │              │                 └─> rejected
            │               │            │              │
            │               │            │              └─> rejected
            │               │            │
            │               │            └─> rejected
            │               │
            └───────────────┴─> archived

Any stage can transition to: withdrew, archived
```

### Stage Change Logic

```typescript
interface StageTransition {
  from: string;
  to: string;
  allowed: boolean;
  autoFields?: Partial<Application>;
}

const STAGE_TRANSITIONS: StageTransition[] = [
  // Forward progression
  { from: 'discovered', to: 'interested', allowed: true },
  { from: 'discovered', to: 'applied', allowed: true, autoFields: { applied_at: 'NOW()' } },
  { from: 'interested', to: 'applied', allowed: true, autoFields: { applied_at: 'NOW()' } },
  { from: 'applied', to: 'screening', allowed: true },
  { from: 'screening', to: 'interviewing', allowed: true, autoFields: { interview_round: 1 } },
  { from: 'interviewing', to: 'offer', allowed: true, autoFields: { outcome: 'offer', outcome_at: 'NOW()' } },

  // Rejections (from any active stage)
  { from: 'applied', to: 'rejected', allowed: true, autoFields: { outcome: 'rejected', outcome_at: 'NOW()' } },
  { from: 'screening', to: 'rejected', allowed: true, autoFields: { outcome: 'rejected', outcome_at: 'NOW()' } },
  { from: 'interviewing', to: 'rejected', allowed: true, autoFields: { outcome: 'rejected', outcome_at: 'NOW()' } },

  // Withdraw (from any stage except terminal)
  { from: '*', to: 'withdrew', allowed: true, autoFields: { outcome: 'withdrew', outcome_at: 'NOW()' } },

  // Archive (from any stage)
  { from: '*', to: 'archived', allowed: true },
];
```

## Gmail Integration

### OAuth 2.0 Setup

**Required Scopes:**
- `https://www.googleapis.com/auth/gmail.readonly` - Read emails
- `https://www.googleapis.com/auth/gmail.labels` - Optional: for labeling matched emails

**OAuth Flow:**
1. User clicks "Connect Gmail" in dashboard
2. Redirect to Google OAuth consent screen
3. Receive authorization code
4. Exchange for access + refresh tokens
5. Store tokens in `gmail_sync_state` table

### Sync Architecture

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│   Dashboard     │     │   API Route      │     │   Gmail API     │
│   "Sync Now"    │────>│ /api/gmail/sync  │────>│   (Google)      │
└─────────────────┘     └──────────────────┘     └─────────────────┘
                               │                         │
                               │  Fetch new emails       │
                               │<────────────────────────│
                               │                         │
                               v
                        ┌──────────────────┐
                        │  Email Matcher   │
                        │  (pattern match) │
                        └──────────────────┘
                               │
                               │  Matched emails
                               v
                        ┌──────────────────┐
                        │  Update apps     │
                        │  + activity log  │
                        └──────────────────┘
```

### Email Detection Patterns

Match emails by sender domain and content patterns:

```typescript
interface ATSEmailPattern {
  name: string;
  senderPatterns: string[];  // Regex for From address
  subjectPatterns: string[];  // Regex for Subject
  bodyPatterns: string[];  // Regex for body content
  stageMapping: Record<string, string>;  // Pattern match -> stage
}

const ATS_EMAIL_PATTERNS: ATSEmailPattern[] = [
  {
    name: 'Greenhouse',
    senderPatterns: [
      /@greenhouse\.io$/i,
      /no-?reply@.*\.greenhouse\.io$/i,
    ],
    subjectPatterns: [
      /application.*received/i,
      /thank you for applying/i,
      /interview invitation/i,
      /next steps/i,
    ],
    bodyPatterns: [
      /greenhouse\.io/i,
      /applied for.*position/i,
    ],
    stageMapping: {
      'application.*received': 'applied',
      'thank you for applying': 'applied',
      'interview invitation': 'screening',
      'schedule.*interview': 'screening',
      'move forward': 'interviewing',
      'unfortunately|not moving forward|other candidates': 'rejected',
      'offer|compensation|excited to extend': 'offer',
    }
  },
  {
    name: 'Lever',
    senderPatterns: [
      /@hire\.lever\.co$/i,
      /no-?reply@.*lever\.co$/i,
    ],
    subjectPatterns: [
      /application.*submitted/i,
      /thank you for your interest/i,
    ],
    bodyPatterns: [
      /lever\.co/i,
    ],
    stageMapping: {
      'application.*submitted': 'applied',
      'schedule.*call': 'screening',
      'interview': 'interviewing',
      'regret|unfortunately|not proceeding': 'rejected',
    }
  },
  {
    name: 'Ashby',
    senderPatterns: [
      /@ashbyhq\.com$/i,
      /jobs@.*\.ashbyhq\.com$/i,
    ],
    subjectPatterns: [
      /application received/i,
      /interview/i,
    ],
    bodyPatterns: [
      /ashbyhq\.com/i,
    ],
    stageMapping: {
      'received': 'applied',
      'interview': 'screening',
      'unfortunately': 'rejected',
    }
  },
  {
    name: 'Generic Recruiter',
    senderPatterns: [
      /recruiter|talent|hiring|careers/i,
    ],
    subjectPatterns: [
      /application|interview|opportunity/i,
    ],
    bodyPatterns: [],
    stageMapping: {
      'application.*received': 'applied',
      'schedule.*interview|phone screen': 'screening',
      'on-?site|final round': 'interviewing',
      'regret|unfortunately|decided not to': 'rejected',
      'offer|excited to': 'offer',
    }
  },
];
```

### Company Matching Algorithm

To match an email to a job application:

```typescript
async function matchEmailToApplication(
  email: GmailMessage,
  applications: Application[]
): Promise<Application | null> {
  // 1. Extract company indicators from email
  const companyHints = extractCompanyHints(email);
  // - Sender domain (e.g., @company.greenhouse.io)
  // - Company name mentions in body
  // - Job title mentions

  // 2. Score each application
  const scored = applications.map(app => ({
    app,
    score: calculateMatchScore(app, companyHints, email)
  }));

  // 3. Return highest score above threshold
  const best = scored.sort((a, b) => b.score - a.score)[0];
  return best.score >= 0.7 ? best.app : null;
}

function calculateMatchScore(
  app: Application,
  hints: CompanyHints,
  email: GmailMessage
): number {
  let score = 0;

  // Company name match (high weight)
  if (hints.companyName &&
      app.job.company_name.toLowerCase().includes(hints.companyName.toLowerCase())) {
    score += 0.5;
  }

  // Domain match
  if (hints.domain && app.job.company_domain === hints.domain) {
    score += 0.3;
  }

  // Job title mentioned
  if (email.body.toLowerCase().includes(app.job.title.toLowerCase())) {
    score += 0.2;
  }

  // Recency bonus (applied within last 30 days)
  if (app.applied_at && daysSince(app.applied_at) < 30) {
    score += 0.1;
  }

  return Math.min(score, 1.0);
}
```

### Sync Implementation

```typescript
// /api/gmail/sync/route.ts

export async function POST(request: Request) {
  const supabase = createClient();

  // 1. Get sync state
  const { data: syncState } = await supabase
    .from('gmail_sync_state')
    .select('*')
    .eq('user_id', 'default')
    .single();

  if (!syncState?.refresh_token) {
    return Response.json({ error: 'Gmail not connected' }, { status: 401 });
  }

  // 2. Refresh access token if needed
  const accessToken = await refreshTokenIfNeeded(syncState);

  // 3. Fetch emails since last sync
  const gmail = new GmailClient(accessToken);
  const query = buildSearchQuery(syncState.last_sync_at);
  const emails = await gmail.listMessages(query);

  // 4. Get active applications for matching
  const { data: applications } = await supabase
    .from('applications')
    .select('*, jobs(*)')
    .not('stage', 'in', '("archived","withdrew")');

  // 5. Process each email
  const results = {
    processed: 0,
    matched: 0,
    errors: [] as string[],
  };

  for (const email of emails) {
    try {
      results.processed++;

      // Skip if already processed
      const { data: existing } = await supabase
        .from('activity_log')
        .select('id')
        .eq('gmail_message_id', email.id)
        .single();

      if (existing) continue;

      // Try to match to application
      const match = await matchEmailToApplication(email, applications);
      if (!match) continue;

      results.matched++;

      // Detect stage from email content
      const detectedStage = detectStageFromEmail(email);

      // Log activity
      await supabase.from('activity_log').insert({
        application_id: match.id,
        event_type: 'email_received',
        event_data: {
          subject: email.subject,
          from: email.from,
          snippet: email.snippet,
          detected_stage: detectedStage,
        },
        source: 'gmail',
        gmail_message_id: email.id,
        occurred_at: email.date,
      });

      // Optionally auto-update stage (if confident)
      if (detectedStage && shouldAutoUpdateStage(match.stage, detectedStage)) {
        await supabase
          .from('applications')
          .update({
            stage: detectedStage,
            stage_updated_at: new Date().toISOString(),
          })
          .eq('id', match.id);
      }

    } catch (err) {
      results.errors.push(`Email ${email.id}: ${err.message}`);
    }
  }

  // 6. Update sync state
  await supabase
    .from('gmail_sync_state')
    .update({
      last_sync_at: new Date().toISOString(),
      last_sync_status: results.errors.length ? 'partial' : 'success',
      last_sync_error: results.errors.join('; ') || null,
      emails_processed: syncState.emails_processed + results.processed,
      matches_found: syncState.matches_found + results.matched,
      updated_at: new Date().toISOString(),
    })
    .eq('user_id', 'default');

  return Response.json(results);
}

function buildSearchQuery(since?: string): string {
  const parts = [
    // ATS senders
    'from:(greenhouse.io OR lever.co OR ashbyhq.com OR "no-reply" OR recruiter OR talent OR hiring)',
    // Job-related subjects
    '(subject:(application OR interview OR opportunity OR position))',
  ];

  if (since) {
    const date = new Date(since);
    parts.push(`after:${date.toISOString().split('T')[0]}`);
  }

  return parts.join(' ');
}
```

## Dashboard UI Components

### 1. Pipeline View (`/pipeline`)

Kanban-style board showing applications by stage.

```typescript
// dashboard/src/app/pipeline/page.tsx

interface PipelineColumn {
  stage: string;
  label: string;
  color: string;
  applications: ApplicationWithJob[];
}

const PIPELINE_COLUMNS: Omit<PipelineColumn, 'applications'>[] = [
  { stage: 'interested', label: 'Interested', color: 'blue' },
  { stage: 'applied', label: 'Applied', color: 'yellow' },
  { stage: 'screening', label: 'Screening', color: 'orange' },
  { stage: 'interviewing', label: 'Interviewing', color: 'purple' },
  { stage: 'offer', label: 'Offer', color: 'green' },
];

export default function PipelinePage() {
  const [applications, setApplications] = useState<ApplicationWithJob[]>([]);
  const [showArchived, setShowArchived] = useState(false);

  // Group by stage
  const columns = useMemo(() => {
    return PIPELINE_COLUMNS.map(col => ({
      ...col,
      applications: applications.filter(a => a.stage === col.stage)
    }));
  }, [applications]);

  return (
    <div className="flex gap-4 overflow-x-auto p-4">
      {columns.map(column => (
        <PipelineColumn
          key={column.stage}
          column={column}
          onDrop={(appId) => handleStageChange(appId, column.stage)}
        />
      ))}
    </div>
  );
}
```

**Column Component:**

```typescript
function PipelineColumn({ column, onDrop }: PipelineColumnProps) {
  return (
    <div className="flex-shrink-0 w-72 bg-gray-50 rounded-lg p-3">
      <div className="flex items-center justify-between mb-3">
        <h3 className="font-medium text-gray-700">{column.label}</h3>
        <span className="text-sm text-gray-500 bg-gray-200 px-2 py-0.5 rounded">
          {column.applications.length}
        </span>
      </div>

      <div className="space-y-2">
        {column.applications.map(app => (
          <ApplicationCard key={app.id} application={app} />
        ))}
      </div>
    </div>
  );
}
```

**Card Component:**

```typescript
function ApplicationCard({ application }: { application: ApplicationWithJob }) {
  const job = application.jobs;

  return (
    <div className="bg-white rounded-lg shadow-sm border p-3 cursor-pointer hover:shadow-md">
      <div className="font-medium text-sm truncate">{job.title}</div>
      <div className="text-xs text-gray-500 truncate">{job.company_name}</div>

      {application.next_interview_at && (
        <div className="mt-2 text-xs text-purple-600 flex items-center gap-1">
          <CalendarIcon className="w-3 h-3" />
          {formatDate(application.next_interview_at)}
        </div>
      )}

      <div className="mt-2 text-xs text-gray-400">
        Updated {formatRelative(application.stage_updated_at)}
      </div>
    </div>
  );
}
```

### 2. Application Detail Drawer

Slide-out panel showing full application details.

```typescript
// dashboard/src/components/application-drawer.tsx

interface ApplicationDrawerProps {
  applicationId: string;
  isOpen: boolean;
  onClose: () => void;
}

export function ApplicationDrawer({ applicationId, isOpen, onClose }: ApplicationDrawerProps) {
  const [application, setApplication] = useState<ApplicationWithDetails | null>(null);
  const [activityLog, setActivityLog] = useState<ActivityEntry[]>([]);

  return (
    <Drawer isOpen={isOpen} onClose={onClose}>
      {application && (
        <>
          {/* Header */}
          <div className="border-b p-4">
            <h2 className="text-lg font-semibold">{application.jobs.title}</h2>
            <div className="text-gray-500">{application.jobs.company_name}</div>
            <StageBadge stage={application.stage} />
          </div>

          {/* Quick Actions */}
          <div className="p-4 border-b flex gap-2">
            <StageDropdown
              current={application.stage}
              onChange={handleStageChange}
            />
            <Button onClick={() => window.open(application.jobs.url)}>
              View Job
            </Button>
          </div>

          {/* Details Form */}
          <div className="p-4 border-b space-y-4">
            <FormField label="Applied Via">
              <Select
                value={application.applied_via}
                onChange={handleFieldChange('applied_via')}
                options={APPLIED_VIA_OPTIONS}
              />
            </FormField>

            <FormField label="Recruiter">
              <Input
                value={application.recruiter_name || ''}
                onChange={handleFieldChange('recruiter_name')}
                placeholder="Name"
              />
              <Input
                value={application.recruiter_email || ''}
                onChange={handleFieldChange('recruiter_email')}
                placeholder="Email"
              />
            </FormField>

            <FormField label="Next Interview">
              <DateTimePicker
                value={application.next_interview_at}
                onChange={handleFieldChange('next_interview_at')}
              />
            </FormField>

            <FormField label="Notes">
              <Textarea
                value={application.notes || ''}
                onChange={handleFieldChange('notes')}
                rows={4}
              />
            </FormField>
          </div>

          {/* Activity Timeline */}
          <div className="p-4">
            <h3 className="font-medium mb-3">Activity</h3>
            <Timeline entries={activityLog} />
          </div>
        </>
      )}
    </Drawer>
  );
}
```

### 3. Gmail Sync Panel

Settings panel for Gmail connection and sync status.

```typescript
// dashboard/src/components/gmail-sync-panel.tsx

export function GmailSyncPanel() {
  const [syncState, setSyncState] = useState<GmailSyncState | null>(null);
  const [syncing, setSyncing] = useState(false);

  const isConnected = !!syncState?.refresh_token;

  async function handleSync() {
    setSyncing(true);
    try {
      const res = await fetch('/api/gmail/sync', { method: 'POST' });
      const result = await res.json();
      // Show toast with results
      toast.success(`Synced: ${result.matched} matches from ${result.processed} emails`);
      // Refresh sync state
      fetchSyncState();
    } finally {
      setSyncing(false);
    }
  }

  return (
    <div className="bg-white rounded-lg border p-4">
      <h3 className="font-medium mb-4">Gmail Integration</h3>

      {isConnected ? (
        <>
          <div className="flex items-center gap-2 text-green-600 mb-4">
            <CheckCircleIcon className="w-5 h-5" />
            <span>Connected</span>
          </div>

          <div className="text-sm text-gray-500 mb-4">
            <div>Last sync: {formatRelative(syncState.last_sync_at)}</div>
            <div>Emails processed: {syncState.emails_processed}</div>
            <div>Matches found: {syncState.matches_found}</div>
          </div>

          <div className="flex gap-2">
            <Button onClick={handleSync} disabled={syncing}>
              {syncing ? 'Syncing...' : 'Sync Now'}
            </Button>
            <Button variant="outline" onClick={handleDisconnect}>
              Disconnect
            </Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-gray-500 mb-4">
            Connect Gmail to automatically detect application status updates from recruiter emails.
          </p>
          <Button onClick={handleConnect}>
            Connect Gmail
          </Button>
        </>
      )}
    </div>
  );
}
```

### 4. Add Application Modal

Modal for manually adding an application (for jobs not in the system).

```typescript
// dashboard/src/components/add-application-modal.tsx

interface AddApplicationFormData {
  job_id?: string;  // If adding from existing job
  // Or manual entry:
  company_name: string;
  job_title: string;
  job_url: string;
  location: string;
  applied_at: string;
  applied_via: string;
  notes: string;
}

export function AddApplicationModal({ isOpen, onClose, onSuccess }: ModalProps) {
  const [mode, setMode] = useState<'existing' | 'manual'>('existing');
  const [form, setForm] = useState<AddApplicationFormData>(initialForm);

  async function handleSubmit() {
    if (mode === 'existing') {
      // Create application for existing job
      await fetch('/api/applications', {
        method: 'POST',
        body: JSON.stringify({ job_id: form.job_id, ...form }),
      });
    } else {
      // Create job + application together
      await fetch('/api/applications/manual', {
        method: 'POST',
        body: JSON.stringify(form),
      });
    }
    onSuccess();
    onClose();
  }

  return (
    <Modal isOpen={isOpen} onClose={onClose}>
      <h2 className="text-lg font-semibold mb-4">Add Application</h2>

      <Tabs value={mode} onChange={setMode}>
        <Tab value="existing">From Discovered Jobs</Tab>
        <Tab value="manual">Manual Entry</Tab>
      </Tabs>

      {mode === 'existing' ? (
        <JobSelector
          value={form.job_id}
          onChange={(id) => setForm({ ...form, job_id: id })}
        />
      ) : (
        <ManualJobForm form={form} onChange={setForm} />
      )}

      <div className="mt-4 flex justify-end gap-2">
        <Button variant="outline" onClick={onClose}>Cancel</Button>
        <Button onClick={handleSubmit}>Add Application</Button>
      </div>
    </Modal>
  );
}
```

### 5. Jobs Table Integration

Add "Start Application" action to existing jobs table.

```typescript
// Update dashboard/src/components/jobs-table.tsx

function JobActions({ job, onStartApplication }: JobActionsProps) {
  return (
    <div className="flex gap-1">
      <Button
        size="sm"
        variant="ghost"
        onClick={() => window.open(job.url)}
      >
        View
      </Button>

      {!job.has_application && (
        <Button
          size="sm"
          variant="outline"
          onClick={() => onStartApplication(job.id)}
        >
          Apply
        </Button>
      )}

      {job.has_application && (
        <Badge variant="success">Tracking</Badge>
      )}
    </div>
  );
}
```

## API Routes

### Applications CRUD

```typescript
// /api/applications/route.ts

// GET /api/applications - List applications
export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const stage = searchParams.get('stage');
  const includeArchived = searchParams.get('archived') === 'true';

  let query = supabase
    .from('applications')
    .select(`
      *,
      jobs (
        id, title, company_name, location, url, fit_category
      )
    `)
    .order('stage_updated_at', { ascending: false });

  if (stage) {
    query = query.eq('stage', stage);
  }

  if (!includeArchived) {
    query = query.neq('stage', 'archived');
  }

  const { data, error } = await query;
  return Response.json(data);
}

// POST /api/applications - Create application
export async function POST(request: Request) {
  const body = await request.json();
  const { job_id, stage = 'interested', ...fields } = body;

  // Create application
  const { data, error } = await supabase
    .from('applications')
    .insert({
      job_id,
      stage,
      ...fields,
    })
    .select()
    .single();

  if (error) {
    return Response.json({ error: error.message }, { status: 400 });
  }

  // Log activity
  await supabase.from('activity_log').insert({
    application_id: data.id,
    event_type: 'stage_change',
    event_data: { from: null, to: stage },
    source: 'manual',
  });

  return Response.json(data);
}
```

```typescript
// /api/applications/[id]/route.ts

// GET /api/applications/[id] - Get single application with activity
export async function GET(
  request: Request,
  { params }: { params: { id: string } }
) {
  const [appResult, activityResult] = await Promise.all([
    supabase
      .from('applications')
      .select('*, jobs(*)')
      .eq('id', params.id)
      .single(),
    supabase
      .from('activity_log')
      .select('*')
      .eq('application_id', params.id)
      .order('occurred_at', { ascending: false }),
  ]);

  return Response.json({
    application: appResult.data,
    activity: activityResult.data,
  });
}

// PATCH /api/applications/[id] - Update application
export async function PATCH(
  request: Request,
  { params }: { params: { id: string } }
) {
  const body = await request.json();
  const { stage, ...fields } = body;

  // Get current state for comparison
  const { data: current } = await supabase
    .from('applications')
    .select('stage')
    .eq('id', params.id)
    .single();

  const updates: any = { ...fields, updated_at: new Date().toISOString() };

  // Handle stage change
  if (stage && stage !== current?.stage) {
    updates.stage = stage;
    updates.stage_updated_at = new Date().toISOString();

    // Auto-set applied_at if moving to applied
    if (stage === 'applied' && !fields.applied_at) {
      updates.applied_at = new Date().toISOString();
    }

    // Auto-set outcome fields for terminal stages
    if (['offer', 'rejected', 'withdrew'].includes(stage)) {
      updates.outcome = stage === 'offer' ? 'offer' : stage;
      updates.outcome_at = new Date().toISOString();
    }

    // Log stage change
    await supabase.from('activity_log').insert({
      application_id: params.id,
      event_type: 'stage_change',
      event_data: { from: current?.stage, to: stage },
      source: 'manual',
    });
  }

  const { data, error } = await supabase
    .from('applications')
    .update(updates)
    .eq('id', params.id)
    .select()
    .single();

  return Response.json(data);
}

// DELETE /api/applications/[id] - Delete application
export async function DELETE(
  request: Request,
  { params }: { params: { id: string } }
) {
  await supabase
    .from('applications')
    .delete()
    .eq('id', params.id);

  return Response.json({ success: true });
}
```

### Manual Application Entry

```typescript
// /api/applications/manual/route.ts

// POST /api/applications/manual - Create job + application together
export async function POST(request: Request) {
  const body = await request.json();
  const { company_name, job_title, job_url, location, ...appFields } = body;

  // Find or create company
  let { data: company } = await supabase
    .from('companies')
    .select('id')
    .ilike('name', company_name)
    .single();

  if (!company) {
    const { data: newCompany } = await supabase
      .from('companies')
      .insert({ name: company_name, source: 'manual' })
      .select()
      .single();
    company = newCompany;
  }

  // Create job
  const { data: job } = await supabase
    .from('jobs')
    .insert({
      company_id: company.id,
      company_name,
      title: job_title,
      url: job_url,
      location,
      source: 'manual',
      fit_category: 'high',  // Manual entries assumed high fit
      first_seen_at: new Date().toISOString(),
    })
    .select()
    .single();

  // Create application
  const { data: application } = await supabase
    .from('applications')
    .insert({
      job_id: job.id,
      stage: 'applied',
      applied_at: appFields.applied_at || new Date().toISOString(),
      ...appFields,
    })
    .select()
    .single();

  // Log activity
  await supabase.from('activity_log').insert({
    application_id: application.id,
    event_type: 'stage_change',
    event_data: { from: null, to: 'applied', manual_entry: true },
    source: 'manual',
  });

  return Response.json({ job, application });
}
```

### Gmail Integration

```typescript
// /api/gmail/auth/route.ts

// GET /api/gmail/auth - Start OAuth flow
export async function GET() {
  const oauth2Client = new OAuth2Client(
    process.env.GMAIL_CLIENT_ID,
    process.env.GMAIL_CLIENT_SECRET,
    `${process.env.NEXT_PUBLIC_BASE_URL}/api/gmail/callback`
  );

  const authUrl = oauth2Client.generateAuthUrl({
    access_type: 'offline',
    scope: ['https://www.googleapis.com/auth/gmail.readonly'],
    prompt: 'consent',
  });

  return Response.redirect(authUrl);
}
```

```typescript
// /api/gmail/callback/route.ts

// GET /api/gmail/callback - OAuth callback
export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const code = searchParams.get('code');

  if (!code) {
    return Response.redirect('/settings?error=no_code');
  }

  const oauth2Client = new OAuth2Client(
    process.env.GMAIL_CLIENT_ID,
    process.env.GMAIL_CLIENT_SECRET,
    `${process.env.NEXT_PUBLIC_BASE_URL}/api/gmail/callback`
  );

  const { tokens } = await oauth2Client.getToken(code);

  // Store tokens
  await supabase
    .from('gmail_sync_state')
    .upsert({
      user_id: 'default',
      access_token: tokens.access_token,
      refresh_token: tokens.refresh_token,
      token_expiry: new Date(tokens.expiry_date!).toISOString(),
      updated_at: new Date().toISOString(),
    });

  return Response.redirect('/settings?gmail=connected');
}
```

```typescript
// /api/gmail/sync/route.ts

// POST /api/gmail/sync - Trigger sync
// (Implementation shown in Gmail Integration section above)

// GET /api/gmail/status - Get sync status
export async function GET() {
  const { data } = await supabase
    .from('gmail_sync_state')
    .select('*')
    .eq('user_id', 'default')
    .single();

  return Response.json({
    connected: !!data?.refresh_token,
    lastSync: data?.last_sync_at,
    status: data?.last_sync_status,
    stats: {
      emailsProcessed: data?.emails_processed || 0,
      matchesFound: data?.matches_found || 0,
    },
  });
}
```

## TypeScript Types

```typescript
// dashboard/src/lib/types.ts

export interface Application {
  id: string;
  job_id: string;
  stage: ApplicationStage;
  stage_updated_at: string;
  applied_at: string | null;
  applied_via: AppliedVia | null;
  resume_version: string | null;
  cover_letter_used: boolean;
  recruiter_name: string | null;
  recruiter_email: string | null;
  hiring_manager_name: string | null;
  hiring_manager_email: string | null;
  referral_contact: string | null;
  next_interview_at: string | null;
  interview_round: number | null;
  outcome: ApplicationOutcome | null;
  outcome_at: string | null;
  offer_amount: string | null;
  rejection_reason: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationWithJob extends Application {
  jobs: Job;
}

export type ApplicationStage =
  | 'discovered'
  | 'interested'
  | 'applied'
  | 'screening'
  | 'interviewing'
  | 'offer'
  | 'rejected'
  | 'withdrew'
  | 'archived';

export type AppliedVia = 'direct' | 'linkedin' | 'referral' | 'recruiter' | 'other';

export type ApplicationOutcome = 'offer' | 'rejected' | 'withdrew' | 'ghosted';

export interface ActivityEntry {
  id: string;
  application_id: string;
  event_type: ActivityEventType;
  event_data: Record<string, any>;
  source: 'manual' | 'gmail' | 'system';
  gmail_message_id: string | null;
  occurred_at: string;
  created_at: string;
}

export type ActivityEventType =
  | 'stage_change'
  | 'note_added'
  | 'interview_scheduled'
  | 'email_received'
  | 'email_sent'
  | 'contact_added'
  | 'document_attached'
  | 'reminder_set'
  | 'outcome_recorded';

export interface GmailSyncState {
  id: string;
  user_id: string;
  last_sync_at: string | null;
  last_sync_status: 'success' | 'partial' | 'error' | null;
  last_sync_error: string | null;
  emails_processed: number;
  matches_found: number;
}
```

## Environment Variables

Add to `.env`:

```bash
# Gmail OAuth (Google Cloud Console)
GMAIL_CLIENT_ID=your-client-id.apps.googleusercontent.com
GMAIL_CLIENT_SECRET=your-client-secret

# Dashboard base URL (for OAuth callback)
NEXT_PUBLIC_BASE_URL=http://localhost:3000  # or production URL
```

**Google Cloud Console Setup:**
1. Create project in Google Cloud Console
2. Enable Gmail API
3. Configure OAuth consent screen (External, limited to test users during dev)
4. Create OAuth 2.0 credentials (Web application)
5. Add authorized redirect URI: `{BASE_URL}/api/gmail/callback`

## Migration Script

Complete SQL migration for production:

```sql
-- Migration: Add CRM tables
-- Run this in Supabase SQL Editor

-- 1. Applications table
CREATE TABLE IF NOT EXISTS applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'discovered',
    stage_updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    applied_at TIMESTAMPTZ,
    applied_via TEXT,
    resume_version TEXT,
    cover_letter_used BOOLEAN DEFAULT FALSE,
    recruiter_name TEXT,
    recruiter_email TEXT,
    hiring_manager_name TEXT,
    hiring_manager_email TEXT,
    referral_contact TEXT,
    next_interview_at TIMESTAMPTZ,
    interview_round INTEGER,
    outcome TEXT,
    outcome_at TIMESTAMPTZ,
    offer_amount TEXT,
    rejection_reason TEXT,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT valid_stage CHECK (stage IN (
        'discovered', 'interested', 'applied', 'screening',
        'interviewing', 'offer', 'rejected', 'withdrew', 'archived'
    )),
    CONSTRAINT valid_outcome CHECK (outcome IS NULL OR outcome IN (
        'offer', 'rejected', 'withdrew', 'ghosted'
    )),
    CONSTRAINT valid_applied_via CHECK (applied_via IS NULL OR applied_via IN (
        'direct', 'linkedin', 'referral', 'recruiter', 'other'
    ))
);

CREATE INDEX IF NOT EXISTS idx_applications_job_id ON applications(job_id);
CREATE INDEX IF NOT EXISTS idx_applications_stage ON applications(stage);
CREATE INDEX IF NOT EXISTS idx_applications_stage_updated ON applications(stage_updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_applications_next_interview ON applications(next_interview_at)
    WHERE next_interview_at IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_applications_job_unique ON applications(job_id);

-- 2. Activity log table
CREATE TABLE IF NOT EXISTS activity_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    application_id UUID NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    event_data JSONB DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'manual',
    gmail_message_id TEXT,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT valid_event_type CHECK (event_type IN (
        'stage_change', 'note_added', 'interview_scheduled',
        'email_received', 'email_sent', 'contact_added',
        'document_attached', 'reminder_set', 'outcome_recorded'
    )),
    CONSTRAINT valid_source CHECK (source IN ('manual', 'gmail', 'system'))
);

CREATE INDEX IF NOT EXISTS idx_activity_log_application ON activity_log(application_id);
CREATE INDEX IF NOT EXISTS idx_activity_log_occurred ON activity_log(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_log_gmail_msg ON activity_log(gmail_message_id)
    WHERE gmail_message_id IS NOT NULL;

-- 3. Gmail sync state table
CREATE TABLE IF NOT EXISTS gmail_sync_state (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'default',
    access_token TEXT,
    refresh_token TEXT,
    token_expiry TIMESTAMPTZ,
    last_history_id TEXT,
    last_sync_at TIMESTAMPTZ,
    last_sync_status TEXT,
    last_sync_error TEXT,
    emails_processed INTEGER DEFAULT 0,
    matches_found INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT valid_sync_status CHECK (last_sync_status IS NULL OR last_sync_status IN (
        'success', 'partial', 'error'
    ))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_gmail_sync_user ON gmail_sync_state(user_id);

-- 4. Add has_application flag to jobs
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS has_application BOOLEAN DEFAULT FALSE;

-- 5. Trigger to sync has_application flag
CREATE OR REPLACE FUNCTION sync_job_application_flag()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE jobs SET has_application = TRUE WHERE id = NEW.job_id;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE jobs SET has_application = FALSE WHERE id = OLD.job_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_sync_job_application ON applications;
CREATE TRIGGER trg_sync_job_application
AFTER INSERT OR DELETE ON applications
FOR EACH ROW EXECUTE FUNCTION sync_job_application_flag();

-- 6. Enable RLS (if not already)
ALTER TABLE applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE activity_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE gmail_sync_state ENABLE ROW LEVEL SECURITY;

-- 7. RLS policies (allow all for service role)
CREATE POLICY "Allow all for service role" ON applications FOR ALL USING (true);
CREATE POLICY "Allow all for service role" ON activity_log FOR ALL USING (true);
CREATE POLICY "Allow all for service role" ON gmail_sync_state FOR ALL USING (true);
```

## Implementation Order

1. **Phase 1: Data Layer**
   - Run migration script
   - Add TypeScript types
   - Create API routes for applications CRUD

2. **Phase 2: Basic UI**
   - Add Application model to Supabase client
   - Build Pipeline view (kanban board)
   - Build Application detail drawer
   - Add "Apply" action to jobs table

3. **Phase 3: Manual Entry**
   - Build Add Application modal
   - Implement manual job+application creation

4. **Phase 4: Gmail Integration**
   - Set up Google Cloud OAuth
   - Implement OAuth flow
   - Build email sync logic
   - Add Gmail sync panel to settings

5. **Phase 5: Polish**
   - Drag-and-drop for stage changes
   - Keyboard shortcuts
   - Email notifications for interviews
   - Analytics dashboard

## Testing Strategy

**Unit Tests:**
- Stage transition validation
- Email pattern matching
- Company matching algorithm

**Integration Tests:**
- Application CRUD via API
- Gmail sync with mock emails
- Activity log creation

**E2E Tests:**
- Create application from job
- Move through pipeline stages
- Gmail OAuth flow (with test account)
