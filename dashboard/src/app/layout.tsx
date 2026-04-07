import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import { Nav } from '@/components/nav'
import { ToastContainer } from '@/components/toast'
import { GlobalFab } from '@/components/global-fab'
import { EnrichProgressBar } from '@/components/enrich-progress-bar'
import { NavigationProgress } from '@/components/navigation-progress'
import { KeyboardShortcuts } from '@/components/keyboard-shortcuts'
import { cookies } from 'next/headers'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'Job Search Bot',
  description: 'Track discovered job opportunities',
}

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const cookieStore = await cookies()
  const session = cookieStore.get('session')

  if (!session?.value) {
    return (
      <html lang="en">
        <body className={inter.className}>
          {children}
        </body>
      </html>
    )
  }

  return (
    <html lang="en">
      <body className={inter.className}>
        <NavigationProgress />
        <div className="flex min-h-screen">
          <Nav />
          <main className="flex-1 p-4 md:p-8 bg-gray-50 pb-20 md:pb-8 overflow-x-hidden">
            {children}
          </main>
        </div>
        <GlobalFab />
        <EnrichProgressBar />
        <ToastContainer />
        <KeyboardShortcuts />
      </body>
    </html>
  )
}
