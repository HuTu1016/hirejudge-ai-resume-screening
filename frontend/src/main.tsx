import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import './index.css'

// 根路径 / 与 /landing 展示智筛 HireJudge 官方落地页，/workbench 与 /login 进入统一认证后的招聘工作台。
const isWorkbench =
  window.location.pathname.startsWith('/workbench') ||
  window.location.pathname.startsWith('/login')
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
