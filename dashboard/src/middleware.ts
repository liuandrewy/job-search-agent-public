import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'
import { createClient } from '@supabase/supabase-js'

async function isValidSession(token: string): Promise<boolean> {
  const sb = createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
  )
  const { data, error } = await sb
    .from('dashboard_sessions')
    .select('expires_at')
    .eq('token', token)
    .single()

  if (error || !data) return false
  return new Date(data.expires_at) > new Date()
}

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl

  // Always allow auth API routes
  if (pathname.startsWith('/api/auth/')) {
    return NextResponse.next()
  }

  // Allow enrich endpoint (called by pipeline, not browser)
  if (pathname.startsWith('/api/enrich')) {
    return NextResponse.next()
  }

  const session = request.cookies.get('session')?.value

  // Login page — redirect to home if already authenticated
  if (pathname === '/login') {
    if (session && (await isValidSession(session))) {
      return NextResponse.redirect(new URL('/', request.url))
    }
    return NextResponse.next()
  }

  // All other routes — require authentication
  if (!session || !(await isValidSession(session))) {
    // API routes get a 401 JSON response (redirects break fetch() calls)
    if (pathname.startsWith('/api/')) {
      return NextResponse.json(
        { error: 'Session expired' },
        { status: 401 }
      )
    }
    return NextResponse.redirect(new URL('/login', request.url))
  }

  return NextResponse.next()
}

export const config = {
  matcher: ['/((?!_next|favicon.ico).*)'],
}
