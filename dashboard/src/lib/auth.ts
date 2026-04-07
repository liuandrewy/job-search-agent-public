import { createClient } from '@supabase/supabase-js'

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL!
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!

function getSupabase() {
  return createClient(supabaseUrl, supabaseAnonKey)
}

export async function hashPassword(password: string, saltHex: string): Promise<string> {
  const data = new TextEncoder().encode(saltHex + password)
  const hashBuffer = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(hashBuffer))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('')
}

export function generateSalt(): string {
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes)
    .map(b => b.toString(16).padStart(2, '0'))
    .join('')
}

export async function verifyCredentials(
  email: string,
  password: string
): Promise<string | null> {
  const sb = getSupabase()
  const { data, error } = await sb
    .from('dashboard_users')
    .select('id, password_hash, password_salt')
    .eq('email', email)
    .single()

  if (error || !data) return null

  const hash = await hashPassword(password, data.password_salt)
  if (hash !== data.password_hash) return null

  return data.id
}

export async function createSession(userId: string): Promise<string> {
  const sb = getSupabase()
  const token = crypto.randomUUID()
  const expiresAt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000).toISOString()

  const { error } = await sb.from('dashboard_sessions').insert({
    user_id: userId,
    token,
    expires_at: expiresAt,
  })

  if (error) throw new Error(`Failed to create session: ${error.message}`)
  return token
}

export async function verifySession(token: string): Promise<boolean> {
  const sb = getSupabase()
  const { data, error } = await sb
    .from('dashboard_sessions')
    .select('expires_at')
    .eq('token', token)
    .single()

  if (error || !data) return false
  return new Date(data.expires_at) > new Date()
}

export async function deleteSession(token: string): Promise<void> {
  const sb = getSupabase()
  await sb.from('dashboard_sessions').delete().eq('token', token)
}
