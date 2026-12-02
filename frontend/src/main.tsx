import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import './index.css'

// 默认进入正式招聘工作区，产品展示页仍可通过 /landing 打开。
const isWorkbench = !window.location.pathname.startsWith('/landing')
const RootPage = isWorkbench
  ? lazy(() => import('./App'))
  : lazy(() => import('./components/landing/StoryHudAndLanding'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 15_000,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={300}>
        <Suspense fallback={null}>
          <RootPage />
        </Suspense>
      </TooltipProvider>
    </QueryClientProvider>
  </StrictMode>
)
