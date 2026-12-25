import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import './index.css'

// 根路径 /、/w/*、/workbench、/login 统一进入智能工作台与认证入口；/landing 保留原智筛产品介绍落地页。
const isLandingPage = window.location.pathname.replace(/\/+$/, '') === '/landing'
const RootPage = isLandingPage
  ? lazy(() => import('./components/landing/StoryHudAndLanding'))
  : lazy(() => import('./App'))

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
