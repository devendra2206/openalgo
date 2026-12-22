import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  FileCode,
  FileText,
  HelpCircle,
  MoreVertical,
  OctagonX,
  Pencil,
  Play,
  Plus,
  Receipt,
  RefreshCw,
  Square,
  Trash2,
  Wallet,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { pythonStrategyApi } from '@/api/python-strategy'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { EmptyState } from '@/components/ui/empty-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { XL_UP_QUERY } from '@/lib/breakpoints'
import { cn } from '@/lib/utils'
import type {
  MasterContractStatus,
  OpenPosition,
  PnlSnapshot,
  PythonStrategy,
  Trade,
} from '@/types/python-strategy'
import { CRYPTO_EXCHANGE_VALUE, SCHEDULE_DAYS, STATUS_LABELS } from '@/types/python-strategy'
import { showToast } from '@/utils/toast'
import { PyBand } from './parts/PyBand'
import { StrategyStatusPill } from './parts/StrategyStatusPill'
import { BAND_BUTTON, INSET, MICRO, RULE } from './parts/styles'

/*
 * One strategy's cells. A block below 1024 (name and status, the status
 * message, the schedule, the two times, the error band, the actions); from
 * 1024 a row whose actions take a second line; from 1280 one row with the
 * actions at its end. The error band always spans the full width.
 */
const ROW_GRID = cn(
  "grid-cols-[minmax(0,1fr)_auto] [grid-template-areas:'name_pill'_'msg_msg'_'sched_sched'_'times_times'_'error_error'_'actions_actions']",
  "lg:grid-cols-[minmax(0,1fr)_15rem_11rem_7.5rem] lg:gap-x-4 lg:[grid-template-areas:'name_status_sched_times'_'error_error_error_error'_'actions_actions_actions_actions']",
  "xl:grid-cols-[minmax(0,1fr)_15rem_12rem_8.5rem_16.5rem] xl:gap-x-3 xl:[grid-template-areas:'name_status_sched_times_actions'_'error_error_error_error_error']"
)

/*
 * From 1280 the actions end the first line and the error band runs under it;
 * below that the band sits above the actions. The band is placed in the
 * document where it is drawn, so its Clear follows the screen for Tab.
 */
const ONE_LINE_ROWS = XL_UP_QUERY

// Row actions: 44 on a phone, 36 on a tablet, 24 on desktop.
const ROW_BUTTON = 'h-11 px-4 text-sm md:h-9 md:px-3 xl:h-6 xl:px-[7px] xl:text-xs'
const ROW_RUN_BUTTON = cn(ROW_BUTTON, 'min-w-24 max-md:flex-1 xl:w-20 xl:min-w-0')
const ROW_ICON_BUTTON = 'size-11 md:size-9 xl:size-6'

/**
 * The schedule as a trader reads it. A strategy saved with no stop time is a
 * crypto strategy running around the clock; filling in a stop time it does
 * not have would say it stops when it never does.
 */
function scheduleWindow(strategy: PythonStrategy): string {
  const start = strategy.schedule_start_time || '09:00'
  if (strategy.schedule_stop_time) return `${start} - ${strategy.schedule_stop_time}`
  const everyDay = new Set(strategy.schedule_days ?? []).size === 7
  if (strategy.exchange === CRYPTO_EXCHANGE_VALUE && everyDay && start === '00:00') return '24/7'
  return `From ${start}, no stop time`
}

export default function PythonStrategyIndex() {
  const navigate = useNavigate()
  const [strategies, setStrategies] = useState<PythonStrategy[]>([])
  const [pnlByStrategy, setPnlByStrategy] = useState<Record<string, PnlSnapshot>>({})
  const [errorCountByStrategy, setErrorCountByStrategy] = useState<Record<string, number>>({})
  const [todayTradesByStrategy, setTodayTradesByStrategy] = useState<Record<string, Trade[]>>({})
  const [expandedTrades, setExpandedTrades] = useState<Set<string>>(new Set())
  const [masterStatus, setMasterStatus] = useState<MasterContractStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState<string | null>(null)
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false)
  const [strategyToDelete, setStrategyToDelete] = useState<PythonStrategy | null>(null)
  const [forceExitDialogOpen, setForceExitDialogOpen] = useState(false)
  const [strategyToForceExit, setStrategyToForceExit] = useState<PythonStrategy | null>(null)
  const [currentTime, setCurrentTime] = useState(new Date())
  const oneLineRows = useMediaQuery(ONE_LINE_ROWS)

  const fetchData = async (silent = false) => {
    try {
      if (!silent) setLoading(true)
      const [strategiesData, statusData] = await Promise.all([
        pythonStrategyApi.getStrategies(),
        pythonStrategyApi.getMasterContractStatus(),
      ])
      setStrategies(strategiesData)
      setMasterStatus(statusData)

      // Fetch PnL snapshots for running strategies only -- a stopped
      // strategy isn't pushing updates, so its last-known snapshot (if any)
      // stays as-is rather than being re-fetched every refresh.
      const running = strategiesData.filter((s) => s.status === 'running')
      const pnlResults = await Promise.allSettled(
        running.map((s) => pythonStrategyApi.getPnl(s.id))
      )
      setPnlByStrategy((prev) => {
        const next = { ...prev }
        running.forEach((s, i) => {
          const result = pnlResults[i]
          if (result.status === 'fulfilled') {
            next[s.id] = result.value
          }
        })
        return next
      })

      // Same pattern for error-mode legs -- only running strategies can have
      // one, and this doubles as the initial load for a badge that's
      // otherwise kept live via the error_update SSE event below.
      const errorResults = await Promise.allSettled(
        running.map((s) => pythonStrategyApi.getErrors(s.id))
      )
      setErrorCountByStrategy((prev) => {
        const next = { ...prev }
        running.forEach((s, i) => {
          const result = errorResults[i]
          if (result.status === 'fulfilled') {
            next[s.id] = result.value.errors.length
          }
        })
        return next
      })

      // Same pattern again for today's trades -- initial load for the
      // Today's Trades panel's count/list, otherwise kept live via the
      // trade_update SSE event below.
      const tradesResults = await Promise.allSettled(
        running.map((s) => pythonStrategyApi.getTrades(s.id, '__today__'))
      )
      setTodayTradesByStrategy((prev) => {
        const next = { ...prev }
        running.forEach((s, i) => {
          const result = tradesResults[i]
          if (result.status === 'fulfilled') {
            next[s.id] = result.value.trades
          }
        })
        return next
      })
    } catch (_error) {
      if (!silent) showToast.error('Failed to load strategies', 'pythonStrategy')
    } finally {
      // react-doctor-disable-next-line react-doctor/no-loading-flag-reset-outside-finally -- the reset is in finally, under the same !silent condition that set the flag; an unconditional reset would let a silent refresh clear the spinner of a visible load still in flight
      if (!silent) setLoading(false)
    }
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: mount-only init of the 1s timer and SSE subscription; adding fetchData would tear down and recreate the EventSource on every render
  useEffect(() => {
    fetchData()
    // Update current time every second
    const timer = setInterval(() => setCurrentTime(new Date()), 1000)

    // Subscribe to SSE for real-time status updates
    const eventSource = new EventSource('/python/api/events')

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        if (data.type === 'connected') {
          return
        }

        // Live PnL push -- update just this strategy's snapshot in place,
        // no full refetch (a status change still triggers the branch below).
        if (data.type === 'pnl_update' && data.strategy_id) {
          setPnlByStrategy((prev) => ({
            ...prev,
            [data.strategy_id]: {
              realized_pnl: data.realized_pnl,
              unrealized_pnl: data.unrealized_pnl,
              total_pnl: data.total_pnl,
              open_positions: data.open_positions,
              updated_at: data.updated_at,
            },
          }))

          // This same push already carries each open leg's live current_price
          // and pnl (~every 0.8s) -- patch a matching OPEN row in place so its
          // LTP/PnL actually ticks live, AND append any leg not already in
          // the list as a fresh OPEN row. Without the append half, a leg that
          // enters while this page is already open (no prior fetch, no
          // trade_update -- that only fires on EXIT) would never appear in
          // the Today's Trades panel at all, including its collapsible
          // toggle staying hidden even though a real open position exists.
          const openPositions: OpenPosition[] = data.open_positions || []
          if (openPositions.length > 0) {
            setTodayTradesByStrategy((prev) => {
              const existing = prev[data.strategy_id] ?? []
              const byLeg = new Map(existing.map((t) => [t.leg, t]))
              let anyPatched = false
              const patched = existing.map((trade) => {
                if (trade.status !== 'OPEN') return trade
                const live = openPositions.find((p) => p.leg_key === trade.leg)
                if (!live) return trade
                anyPatched = true
                return {
                  ...trade,
                  exit_px: String(live.current_price),
                  pnl_rupees: live.pnl.toFixed(2),
                }
              })
              const newRows: Trade[] = openPositions
                .filter((p) => !byLeg.has(p.leg_key))
                .map((p) => ({
                  leg: p.leg_key,
                  symbol: p.symbol,
                  quantity: String(p.quantity),
                  direction: p.direction,
                  entry_time: p.entry_time ?? '',
                  entry_px: String(p.entry_price),
                  exit_time: '',
                  exit_px: String(p.current_price),
                  pnl_points: '',
                  pnl_rupees: p.pnl.toFixed(2),
                  exit_reason: '',
                  execution_id: p.execution_id != null ? String(p.execution_id) : 'legacy',
                  status: 'OPEN' as const,
                }))
              if (!anyPatched && newRows.length === 0) return prev
              return { ...prev, [data.strategy_id]: [...patched, ...newRows] }
            })
          }
          return
        }

        // A leg entered/left error mode -- re-fetch just this strategy's
        // error count rather than trying to reconstruct it from the partial
        // per-leg event payload.
        if (data.type === 'error_update' && data.strategy_id) {
          pythonStrategyApi
            .getErrors(data.strategy_id)
            .then((res) => {
              setErrorCountByStrategy((prev) => ({
                ...prev,
                [data.strategy_id]: res.errors.length,
              }))
            })
            .catch(() => {})
          return
        }

        // A leg just closed -- re-fetch this strategy's today's-trades list
        // (deliberately no trade data carried on the event itself, same
        // re-fetch-on-notify style as error_update above) so the Today's
        // Trades panel updates live regardless of whether it's currently
        // expanded or collapsed (the collapsed count still needs to stay
        // current).
        if (data.type === 'trade_update' && data.strategy_id) {
          pythonStrategyApi
            .getTrades(data.strategy_id, '__today__')
            .then((res) => {
              setTodayTradesByStrategy((prev) => ({
                ...prev,
                [data.strategy_id]: res.trades,
              }))
            })
            .catch(() => {})
          return
        }

        // Refresh data silently when we receive a status update
        if (data.strategy_id && data.status) {
          fetchData(true) // Silent refresh
        }
      } catch (_e) {
        // Ignore parse errors (heartbeat messages)
      }
    }

    eventSource.onerror = () => {}

    return () => {
      clearInterval(timer)
      eventSource.close()
    }
  }, [])

  const handleStart = async (strategy: PythonStrategy) => {
    try {
      setActionLoading(strategy.id)
      const response = await pythonStrategyApi.startStrategy(strategy.id)
      if (response.status === 'success') {
        // Use response message which differs for immediate start vs armed for schedule
        showToast.success(response.message || `Strategy ${strategy.name} started`, 'pythonStrategy')
        fetchData()
      } else {
        showToast.error(response.message || 'Failed to start strategy', 'pythonStrategy')
      }
    } catch (error: unknown) {
      // Extract error message from Axios response
      const axiosError = error as { response?: { data?: { message?: string } } }
      const errorMessage = axiosError.response?.data?.message || 'Failed to start strategy'
      showToast.error(errorMessage, 'pythonStrategy')
    } finally {
      setActionLoading(null)
    }
  }

  const handleStop = async (strategy: PythonStrategy) => {
    try {
      setActionLoading(strategy.id)
      const response = await pythonStrategyApi.stopStrategy(strategy.id)
      if (response.status === 'success') {
        // Use response message which differs for running vs scheduled strategies
        showToast.success(response.message || `Strategy ${strategy.name} stopped`, 'pythonStrategy')
        fetchData()
      } else {
        showToast.error(response.message || 'Failed to stop strategy', 'pythonStrategy')
      }
    } catch (_error) {
      showToast.error('Failed to stop strategy', 'pythonStrategy')
    } finally {
      setActionLoading(null)
    }
  }

  const handleClearError = async (strategy: PythonStrategy) => {
    try {
      setActionLoading(strategy.id)
      const response = await pythonStrategyApi.clearError(strategy.id)
      if (response.status === 'success') {
        showToast.success('Error cleared', 'pythonStrategy')
        fetchData()
      } else {
        showToast.error(response.message || 'Failed to clear error', 'pythonStrategy')
      }
    } catch (_error) {
      showToast.error('Failed to clear error', 'pythonStrategy')
    } finally {
      setActionLoading(null)
    }
  }

  const handleDelete = async () => {
    if (!strategyToDelete) return
    try {
      setActionLoading(strategyToDelete.id)
      const response = await pythonStrategyApi.deleteStrategy(strategyToDelete.id)
      if (response.status === 'success') {
        showToast.success('Strategy deleted', 'pythonStrategy')
        setStrategies(strategies.filter((s) => s.id !== strategyToDelete.id))
      } else {
        showToast.error(response.message || 'Failed to delete strategy', 'pythonStrategy')
      }
    } catch (_error) {
      showToast.error('Failed to delete strategy', 'pythonStrategy')
    } finally {
      setActionLoading(null)
      setDeleteDialogOpen(false)
      setStrategyToDelete(null)
    }
  }

  const handleForceExit = async () => {
    if (!strategyToForceExit) return
    try {
      setActionLoading(strategyToForceExit.id)
      const response = await pythonStrategyApi.forceExitStrategy(strategyToForceExit.id)
      if (response.status === 'success') {
        showToast.success(
          'Force exit requested -- closing all open positions, then stopping',
          'pythonStrategy'
        )
      } else {
        showToast.error(response.message || 'Failed to request force exit', 'pythonStrategy')
      }
    } catch (error: unknown) {
      const axiosError = error as { response?: { data?: { message?: string } } }
      const errorMessage = axiosError.response?.data?.message || 'Failed to request force exit'
      showToast.error(errorMessage, 'pythonStrategy')
    } finally {
      setActionLoading(null)
      setForceExitDialogOpen(false)
      setStrategyToForceExit(null)
    }
  }

  const toggleTodaysTrades = (strategyId: string) => {
    setExpandedTrades((prev) => {
      const next = new Set(prev)
      if (next.has(strategyId)) {
        next.delete(strategyId)
      } else {
        next.add(strategyId)
      }
      return next
    })
  }

  const handleExport = async (strategy: PythonStrategy) => {
    try {
      const blob = await pythonStrategyApi.exportStrategy(strategy.id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = strategy.file_name
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      URL.revokeObjectURL(url)
      showToast.success('Strategy exported', 'pythonStrategy')
    } catch (_error) {
      showToast.error('Failed to export strategy', 'pythonStrategy')
    }
  }

  const handleCheckContracts = async () => {
    try {
      setActionLoading('master')
      const response = await pythonStrategyApi.checkAndStartPending()
      if (response.status === 'success') {
        const started = response.data?.started || 0
        showToast.success(`Started ${started} pending strategies`, 'pythonStrategy')
        fetchData()
      } else {
        showToast.error(response.message || 'Failed to check contracts', 'pythonStrategy')
      }
    } catch (_error) {
      showToast.error('Failed to check contracts', 'pythonStrategy')
    } finally {
      setActionLoading(null)
    }
  }

  const formatScheduleDays = (days: string[]) => {
    if (!days || days.length === 0) return ''
    if (days.length === 7) return 'Every day'
    if (days.length === 5 && !days.includes('sat') && !days.includes('sun')) return 'Weekdays'
    return days
      .map((d) => SCHEDULE_DAYS.find((sd) => sd.value === d)?.label.slice(0, 3) || d)
      .join(', ')
  }

  const formatTime = (timeStr: string | null) => {
    if (!timeStr) return '--'
    return new Date(timeStr).toLocaleString('en-IN', {
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  // Stats
  const stats = {
    total: strategies.length,
    running: strategies.filter((s) => s.status === 'running').length,
    scheduled: strategies.filter((s) => s.is_scheduled).length,
    // Sum of live PnL across currently-running strategies only -- a stopped
    // strategy's last-known snapshot isn't included, since it's no longer
    // contributing to today's live total. Same values already shown on each
    // card's PNL button, just aggregated here.
    totalPnl: strategies
      .filter((s) => s.status === 'running')
      .reduce((sum, s) => sum + (pnlByStrategy[s.id]?.total_pnl ?? 0), 0),
  }

  const band = (
    <PyBand
      title="Python Strategies"
      context={
        <p className="text-text-2 min-w-0 text-sm leading-5 md:truncate">
          Manage and run your Python trading scripts
        </p>
      }
      actions={
        <>
          <Button
            variant="outline"
            className={cn(BAND_BUTTON, 'max-md:flex-1')}
            onClick={() => navigate('/python/guide')}
          >
            <HelpCircle className="h-4 w-4" />
            Guide
          </Button>
          <Button
            variant="outline"
            className={cn(BAND_BUTTON, 'max-md:flex-1')}
            onClick={() => fetchData()}
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </Button>
          <Button
            className={cn(BAND_BUTTON, 'max-md:flex-[1.4]')}
            onClick={() => navigate('/python/new')}
          >
            <Plus className="h-4 w-4" />
            Add Strategy
          </Button>
        </>
      }
    />
  )

  return (
    <div data-page-flush className="flex min-w-0 flex-col">
      {band}

      {/* Summary: three counts, the master contract state and the host's clock */}
      <div
        className={cn(
          'bg-surface grid grid-cols-4 border-b border-line lg:grid-cols-[repeat(4,minmax(0,8.5rem))_minmax(0,16rem)_minmax(0,1fr)]',
          RULE
        )}
      >
        <StatCell label="Total" value={stats.total} loading={loading} />
        <StatCell label="Running" value={stats.running} loading={loading} />
        <StatCell label="Scheduled" value={stats.scheduled} loading={loading} />
        <StatCell
          label="Total PNL"
          value={`${stats.totalPnl >= 0 ? '+' : ''}\u20B9${stats.totalPnl.toFixed(0)}`}
          valueClassName={stats.totalPnl >= 0 ? 'text-profit' : 'text-loss'}
          loading={loading}
          last
        />
        <div
          className={cn(
            'col-span-4 flex min-h-14 items-center justify-between gap-3 border-t border-line py-2 lg:col-span-1 lg:flex-col lg:items-start lg:justify-center lg:gap-1 lg:border-t-0 lg:border-r',
            INSET,
            RULE
          )}
        >
          <span className={MICRO}>Master Contract</span>
          {loading ? (
            <Skeleton className="h-6 w-24" />
          ) : (
            <div className="flex items-center gap-3">
              <span className="text-foreground flex items-center gap-2 text-base leading-6">
                <span
                  aria-hidden="true"
                  className={cn(
                    'size-2 shrink-0 rounded-full',
                    masterStatus?.ready ? 'bg-profit' : 'bg-warning'
                  )}
                />
                {masterStatus?.ready ? 'Ready' : 'Not Ready'}
              </span>
              {!masterStatus?.ready && (
                <Button
                  size="xs"
                  variant="outline"
                  className="h-11 px-4 text-sm md:h-9 md:px-3 xl:h-6 xl:px-[7px] xl:text-xs"
                  onClick={handleCheckContracts}
                  disabled={actionLoading === 'master'}
                >
                  Check
                </Button>
              )}
            </div>
          )}
        </div>
        <div
          className={cn(
            'col-span-4 flex min-h-14 items-center justify-between gap-3 border-t border-line py-2 lg:col-span-1 lg:flex-col lg:items-end lg:justify-center lg:gap-1 lg:border-t-0',
            INSET,
            RULE
          )}
        >
          <span className={MICRO}>Current IST:</span>
          <span className="text-foreground flex items-center gap-2 font-mono text-sm leading-5 tabular-nums md:text-base md:leading-6">
            <Clock aria-hidden="true" className="text-text-2 h-4 w-4" />
            {currentTime.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
          </span>
        </div>
      </div>

      {/* Strategies: one row per strategy from 1024, a block per strategy below */}
      <div className="bg-surface">
        <div
          className={cn(
            'bg-raised hidden h-10 items-center border-b border-line lg:grid xl:h-8',
            ROW_GRID,
            INSET,
            RULE
          )}
        >
          <span className={cn(MICRO, '[grid-area:name]')}>Strategy</span>
          <span className={cn(MICRO, '[grid-area:status]')}>Status</span>
          <span className={cn(MICRO, '[grid-area:sched]')}>Schedule</span>
          <span className={cn(MICRO, 'flex flex-col [grid-area:times]')}>
            <span>Last Started</span>
            <span>Last Stopped</span>
          </span>
        </div>

        {loading ? (
          <div aria-hidden="true">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className={cn(
                  'grid items-center border-b border-grid py-3 xl:py-2',
                  ROW_GRID,
                  INSET
                )}
              >
                <div className="flex flex-col gap-1.5 [grid-area:name]">
                  <Skeleton className="h-4 w-40" />
                  <Skeleton className="h-3 w-56 max-w-full" />
                </div>
                <div className="flex flex-col gap-1.5 max-lg:hidden lg:[grid-area:status]">
                  <Skeleton className="h-4 w-20" />
                  <Skeleton className="h-3 w-36" />
                </div>
                <div className="flex flex-col gap-1.5 [grid-area:sched] max-lg:mt-3">
                  <Skeleton className="h-4 w-28" />
                  <Skeleton className="h-3 w-16" />
                </div>
                <div className="flex flex-col gap-1.5 max-lg:hidden lg:[grid-area:times]">
                  <Skeleton className="h-3 w-24" />
                  <Skeleton className="h-3 w-24" />
                </div>
                <div className="mt-3 flex gap-2 [grid-area:actions] lg:mt-2 xl:mt-0 xl:justify-end">
                  <Skeleton className="h-11 w-24 md:h-9 xl:h-6 xl:w-20" />
                  <Skeleton className="h-11 w-24 md:h-9 xl:h-6 xl:w-20" />
                  <Skeleton className="h-11 w-11 md:h-9 md:w-9 xl:h-6 xl:w-6" />
                </div>
              </div>
            ))}
          </div>
        ) : strategies.length === 0 ? (
          <div className={cn('border-b border-line py-8', RULE)}>
            <EmptyState
              icon={FileCode}
              title="No Python Strategies"
              description="Upload your first Python trading script to get started."
              action={
                <Button
                  variant="secondary"
                  className={BAND_BUTTON}
                  onClick={() => navigate('/python/new')}
                >
                  <Plus className="h-4 w-4" />
                  Add Strategy
                </Button>
              }
            />
          </div>
        ) : (
          <ul>
            {strategies.map((strategy) => {
              const label = STATUS_LABELS[strategy.status] || strategy.status
              const message = strategy.status_message
              // The message under the pill, unless it only repeats the pill or the error band.
              const showMessage = Boolean(
                message && message !== label && message !== strategy.error_message
              )
              const errorBand = strategy.status === 'error' && strategy.error_message && (
                <Alert variant="destructive" className="mt-3 [grid-area:error] lg:mt-2">
                  <AlertTriangle className="h-4 w-4" />
                  <AlertDescription className="flex items-start justify-between gap-3">
                    <span className="min-w-0 break-words">{strategy.error_message}</span>
                    <Button
                      variant="link"
                      size="xs"
                      className="-my-1 h-11 shrink-0 text-sm md:h-7 md:text-xs"
                      onClick={() => handleClearError(strategy)}
                    >
                      Clear
                    </Button>
                  </AlertDescription>
                </Alert>
              )
              return (
                <li
                  key={strategy.id}
                  className={cn('grid border-b border-grid py-3 xl:py-2', ROW_GRID, INSET)}
                >
                  <div className="flex min-w-0 flex-col [grid-area:name] lg:justify-center">
                    <span className="text-foreground text-sm leading-5 font-medium [overflow-wrap:anywhere]">
                      {strategy.name}
                    </span>
                    <span className="text-text-3 font-mono text-xs leading-4 [overflow-wrap:anywhere]">
                      {strategy.file_name}
                    </span>
                  </div>

                  <div className="max-lg:contents lg:flex lg:min-w-0 lg:flex-col lg:justify-center lg:[grid-area:status]">
                    <Tooltip>
                      <TooltipTrigger className="w-fit self-start rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring max-lg:[grid-area:pill] max-lg:justify-self-end">
                        <StrategyStatusPill status={strategy.status} />
                      </TooltipTrigger>
                      <TooltipContent>
                        {strategy.status_message || STATUS_LABELS[strategy.status]}
                      </TooltipContent>
                    </Tooltip>
                    {showMessage && (
                      <span className="text-text-2 min-w-0 text-xs leading-4 max-lg:mt-1 max-lg:[grid-area:msg] lg:truncate">
                        {message}
                      </span>
                    )}
                  </div>

                  <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 [grid-area:sched] max-lg:mt-3 lg:flex-col lg:flex-nowrap lg:justify-center lg:gap-0">
                    <div className="flex min-w-0 items-baseline gap-2 max-lg:contents">
                      <span className="text-foreground font-mono text-sm leading-5 whitespace-nowrap tabular-nums">
                        {scheduleWindow(strategy)}
                      </span>
                      {strategy.exchange && (
                        <Badge
                          variant="secondary"
                          className="font-mono max-lg:order-last max-lg:ml-auto"
                        >
                          {strategy.exchange}
                        </Badge>
                      )}
                    </div>
                    <span className="text-text-2 text-xs leading-4">
                      {formatScheduleDays(
                        strategy.schedule_days?.length
                          ? strategy.schedule_days
                          : ['mon', 'tue', 'wed', 'thu', 'fri']
                      )}
                    </span>
                  </div>

                  <dl className="grid grid-cols-2 gap-x-3 [grid-area:times] max-lg:mt-3 lg:grid-cols-1 lg:content-center">
                    <div className="flex min-w-0 flex-col">
                      <dt className={cn(MICRO, 'lg:sr-only')}>Last Started</dt>
                      <dd className="text-text-2 font-mono text-xs leading-4 whitespace-nowrap">
                        {formatTime(strategy.last_started)}
                      </dd>
                    </div>
                    <div className="flex min-w-0 flex-col">
                      <dt className={cn(MICRO, 'lg:sr-only')}>Last Stopped</dt>
                      <dd className="text-text-2 font-mono text-xs leading-4 whitespace-nowrap">
                        {formatTime(strategy.last_stopped)}
                      </dd>
                    </div>
                  </dl>

                  {/* Error Message, above the actions below 1280 */}
                  {oneLineRows ? null : errorBand}

                  {/* Action Buttons */}
                  <div className="mt-3 flex flex-wrap items-center gap-2 [grid-area:actions] lg:mt-2 xl:mt-0 xl:justify-end xl:gap-1.5 xl:self-center">
                    {strategy.status === 'running' || strategy.status === 'scheduled' ? (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant={strategy.status === 'running' ? 'danger-outline' : 'outline'}
                            size="xs"
                            className={ROW_RUN_BUTTON}
                            onClick={() => handleStop(strategy)}
                            disabled={actionLoading === strategy.id}
                          >
                            <Square className="h-4 w-4 xl:size-3.5" />
                            {strategy.status === 'running' ? 'Stop' : 'Cancel'}
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>
                          {strategy.status === 'running'
                            ? 'Stop running strategy'
                            : 'Cancel scheduled auto-start'}
                        </TooltipContent>
                      </Tooltip>
                    ) : (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="secondary"
                            size="xs"
                            className={ROW_RUN_BUTTON}
                            onClick={() => handleStart(strategy)}
                            disabled={actionLoading === strategy.id}
                          >
                            <Play className="h-4 w-4 xl:size-3.5" />
                            Start
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Start strategy</TooltipContent>
                      </Tooltip>
                    )}

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          variant="outline"
                          size="xs"
                          className={ROW_BUTTON}
                          asChild
                          disabled={strategy.status === 'running'}
                        >
                          <Link to={`/python/${strategy.id}/schedule`}>
                            <Pencil className="h-4 w-4 xl:size-3.5" />
                            <span>Schedule</span>
                          </Link>
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>
                        {strategy.schedule_start_time ? scheduleWindow(strategy) : 'Edit schedule'}
                      </TooltipContent>
                    </Tooltip>

                    {strategy.status === 'running' && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="destructive"
                            size="xs"
                            className={ROW_BUTTON}
                            onClick={() => {
                              setStrategyToForceExit(strategy)
                              setForceExitDialogOpen(true)
                            }}
                            disabled={actionLoading === strategy.id}
                          >
                            <OctagonX className="h-4 w-4 xl:size-3.5" />
                            <span>Force Exit</span>
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>
                          Close every open position (short legs first, then long) and stop
                        </TooltipContent>
                      </Tooltip>
                    )}

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          variant="outline"
                          size="xs"
                          asChild
                          className={cn(
                            ROW_BUTTON,
                            pnlByStrategy[strategy.id]
                              ? pnlByStrategy[strategy.id].total_pnl >= 0
                                ? 'text-profit'
                                : 'text-loss'
                              : ''
                          )}
                        >
                          <Link to={`/python/${strategy.id}/pnl`}>
                            <Wallet className="h-4 w-4 xl:size-3.5" />
                            <span>
                              {pnlByStrategy[strategy.id]
                                ? `\u20B9${pnlByStrategy[strategy.id].total_pnl.toFixed(0)}`
                                : 'PNL'}
                            </span>
                          </Link>
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>
                        {pnlByStrategy[strategy.id]
                          ? `Realized \u20B9${pnlByStrategy[strategy.id].realized_pnl.toFixed(0)} + Unrealized \u20B9${pnlByStrategy[strategy.id].unrealized_pnl.toFixed(0)}`
                          : 'View PnL'}
                      </TooltipContent>
                    </Tooltip>

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button variant="outline" size="xs" className={ROW_BUTTON} asChild>
                          <Link to={`/python/${strategy.id}/trades`}>
                            <Receipt className="h-4 w-4 xl:size-3.5" />
                            <span>Trades</span>
                          </Link>
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Today's trades</TooltipContent>
                    </Tooltip>

                    {!!errorCountByStrategy[strategy.id] && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button variant="destructive" size="xs" asChild className={ROW_BUTTON}>
                            <Link to={`/python/${strategy.id}/errors`}>
                              <AlertTriangle className="h-4 w-4 xl:size-3.5" />
                              <span>{errorCountByStrategy[strategy.id]} needs attention</span>
                            </Link>
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>
                          An order failed and needs Retry/Cancel/Manually Completed
                        </TooltipContent>
                      </Tooltip>
                    )}

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button variant="ghost" size="icon-xs" className={ROW_ICON_BUTTON} asChild>
                          <Link to={`/python/${strategy.id}/logs`} aria-label="View logs">
                            <FileText className="h-4 w-4" />
                          </Link>
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>View logs</TooltipContent>
                    </Tooltip>

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button variant="ghost" size="icon-xs" className={ROW_ICON_BUTTON} asChild>
                          <Link to={`/python/${strategy.id}/edit`} aria-label="Edit code">
                            <FileCode className="h-4 w-4" />
                          </Link>
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Edit code</TooltipContent>
                    </Tooltip>

                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-xs"
                          className={cn(ROW_ICON_BUTTON, 'ml-auto xl:ml-0')}
                          aria-label="Strategy actions menu"
                        >
                          <MoreVertical className="h-4 w-4" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem
                          className="max-md:min-h-11"
                          onClick={() => handleExport(strategy)}
                        >
                          <Download className="h-4 w-4" />
                          Export
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          variant="destructive"
                          className="max-md:min-h-11"
                          disabled={strategy.status === 'running'}
                          onClick={() => {
                            setStrategyToDelete(strategy)
                            setDeleteDialogOpen(true)
                          }}
                        >
                          <Trash2 className="h-4 w-4" />
                          Delete
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>

                  {/* Error Message, under the row's one line from 1280 */}
                  {oneLineRows ? errorBand : null}

                  {(todayTradesByStrategy[strategy.id]?.length ?? 0) > 0 && (
                    <div className="col-span-full mt-3 pt-3 border-t border-line">
                      <button
                        type="button"
                        onClick={() => toggleTodaysTrades(strategy.id)}
                        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                      >
                        {expandedTrades.has(strategy.id) ? (
                          <ChevronUp className="h-3 w-3" />
                        ) : (
                          <ChevronDown className="h-3 w-3" />
                        )}
                        Today's Trades ({todayTradesByStrategy[strategy.id]?.length ?? 0})
                      </button>

                      {expandedTrades.has(strategy.id) && (
                        <div className="mt-2 overflow-x-auto">
                          <table className="w-full text-xs">
                            <thead>
                              <tr className="text-muted-foreground border-b">
                                <th className="text-left py-1 pr-2 font-medium">Leg</th>
                                <th className="text-left py-1 px-2 font-medium">Symbol</th>
                                <th className="text-right py-1 px-2 font-medium">Qty</th>
                                <th className="text-right py-1 px-2 font-medium">Entry</th>
                                <th className="text-right py-1 px-2 font-medium">LTP/Exit</th>
                                <th className="text-right py-1 px-2 font-medium">PnL</th>
                                <th className="text-left py-1 pl-2 font-medium">Reason</th>
                              </tr>
                            </thead>
                            <tbody>
                              {[...todayTradesByStrategy[strategy.id]]
                                .reverse()
                                .slice(0, 5)
                                .map((trade, i) => {
                                  const pnlRupees = Number.parseFloat(trade.pnl_rupees)
                                  const isOpen = trade.status === 'OPEN'
                                  return (
                                    // biome-ignore lint/suspicious/noArrayIndexKey: trade rows have no stable unique id in the CSV
                                    <tr key={i} className="border-b last:border-0">
                                      <td className="py-1 pr-2 font-medium">{trade.leg}</td>
                                      <td className="py-1 px-2 font-mono text-[10px] text-muted-foreground">
                                        {trade.symbol}
                                      </td>
                                      <td className="text-right py-1 px-2">{trade.quantity}</td>
                                      <td className="text-right py-1 px-2">{trade.entry_px}</td>
                                      <td className="text-right py-1 px-2">
                                        {trade.exit_px}
                                        {isOpen && (
                                          <span className="ml-1 inline-block h-1.5 w-1.5 rounded-full bg-blue-500 animate-pulse" />
                                        )}
                                      </td>
                                      <td
                                        className={`text-right py-1 px-2 ${
                                          pnlRupees >= 0 ? 'text-profit' : 'text-loss'
                                        }`}
                                      >
                                        ₹{trade.pnl_rupees}
                                      </td>
                                      <td className="py-1 pl-2 text-muted-foreground">
                                        {isOpen ? 'OPEN' : trade.exit_reason}
                                      </td>
                                    </tr>
                                  )
                                })}
                            </tbody>
                          </table>
                          {todayTradesByStrategy[strategy.id].length > 5 && (
                            <Link
                              to={`/python/${strategy.id}/trades`}
                              className="block text-right text-xs text-primary hover:underline mt-1"
                            >
                              View all trades →
                            </Link>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>

      {/* Delete Dialog */}
      <Dialog open={deleteDialogOpen} onOpenChange={setDeleteDialogOpen}>
        <DialogContent className="sm:max-w-[400px]">
          <DialogHeader>
            <DialogTitle>Delete Strategy</DialogTitle>
            <DialogDescription>
              Are you sure you want to delete "{strategyToDelete?.name}"? This will remove the
              strategy file and all associated logs.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              className="max-sm:h-11"
              onClick={() => setDeleteDialogOpen(false)}
            >
              Cancel
            </Button>
            <Button variant="destructive" className="max-sm:h-11" onClick={handleDelete}>
              Delete Strategy
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Force Exit Dialog */}
      <Dialog open={forceExitDialogOpen} onOpenChange={setForceExitDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Force Exit "{strategyToForceExit?.name}"?</DialogTitle>
            <DialogDescription>
              This will immediately close every open position for this strategy at the current
              market price -- short legs first, then long legs -- and stop it. This cannot be
              undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setForceExitDialogOpen(false)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={handleForceExit}>
              Force Exit All Positions
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

/** One count in the summary strip: a micro label over the figure in mono. */
function StatCell({
  label,
  value,
  loading,
  last = false,
  valueClassName,
}: {
  label: string
  value: number | string
  loading: boolean
  /** Colour for a figure that carries a sign, such as profit or loss. */
  valueClassName?: string
  /** The third count closes the phone's row, so it draws no right hairline there. */
  last?: boolean
}) {
  return (
    <div
      className={cn(
        'flex min-w-0 flex-col gap-1 border-line py-3',
        last ? 'lg:border-r' : 'border-r',
        INSET,
        RULE
      )}
    >
      <span className={cn(MICRO, 'truncate')}>{label}</span>
      {loading ? (
        <Skeleton className="h-7 w-10" />
      ) : (
        <span
          className={cn(
            'font-mono text-lg leading-7 font-medium tabular-nums xl:text-xl',
            valueClassName ?? 'text-foreground'
          )}
        >
          {value}
        </span>
      )}
    </div>
  )
}
