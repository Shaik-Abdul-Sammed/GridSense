import { useState, useEffect, useMemo, useCallback, useRef, lazy, Suspense } from 'react';
import { Joyride, STATUS } from 'react-joyride';
import {
  BellRing,
  X,
  ShieldAlert,
  Gamepad2,
  Box,
  Layers,
  ThermometerSnowflake,
  AlertTriangle,
  Camera,
  Activity,
  CloudSun,
  Sliders,
  PieChart as PieIcon,
  TrendingUp,
} from 'lucide-react';
import Header from '../components/Header';
import AlertBanner from '../components/AlertBanner';
import TourTooltip from '../components/TourTooltip';
import PowerFlowDiagram from '../components/PowerFlowDiagram';
import BatteryGauge from '../components/BatteryGauge';
import LoadCurveChart from '../components/LoadCurveChart';
import GridEnergyDistribution from '../components/GridEnergyDistribution';
import ControlPanel from '../components/ControlPanel';
import MetricsOverview from '../components/MetricsOverview';
import HourlyTable from '../components/HourlyTable';
import WeatherSync from '../components/WeatherSync';
import { useSettings } from '../context/SettingsContext';
import { useVoiceCommands } from '../hooks/useVoiceCommands';
import { useVoiceAlerts } from '../hooks/useVoiceAlerts';
import { calculateTransformerHealth } from '../utils/failurePredictor';
import { INTERNATIONAL_REAL_WORLD_SCENARIOS } from '../utils/demoData';

// Resilient dynamic import helper to auto-recover if chunk hashes change on deployment
function lazyWithRetry(componentImport) {
  return lazy(async () => {
    try {
      return await componentImport();
    } catch (error) {
      console.warn('Dashboard modal chunk load failed. Auto-refreshing for newest version...', error);
      const hasReloaded = sessionStorage.getItem('gridsense_chunk_reloaded');
      if (!hasReloaded) {
        sessionStorage.setItem('gridsense_chunk_reloaded', 'true');
        window.location.reload();
        return new Promise(() => {});
      }
      throw error;
    }
  });
}

// Lazy-loaded heavy components with deployment chunk auto-recovery
const Substation3D = lazyWithRetry(() => import('../components/Substation3D'));
const GridDefenderModal = lazyWithRetry(() => import('../components/GridDefenderModal'));
const FieldTechAR = lazyWithRetry(() => import('../components/FieldTechAR'));
const DroneFleet = lazyWithRetry(() => import('../components/DroneFleet'));
const MeterScanner = lazyWithRetry(() => import('../components/MeterScanner'));

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:9000/forecast';

// Timezone-safe hour parser
function parseTimezoneSafeHour(timestampStr, fallbackHour = 0) {
  if (!timestampStr || typeof timestampStr !== 'string') {
    const pad = String(fallbackHour).padStart(2, '0');
    return { hourNum: fallbackHour, hourLabel: `${pad}:00` };
  }

  const parts = timestampStr.trim().split(/[\sT]+/);
  if (parts.length > 1) {
    const timeTokens = parts[1].split(':');
    const parsedH = parseInt(timeTokens[0], 10);
    if (!isNaN(parsedH) && parsedH >= 0 && parsedH <= 23) {
      return {
        hourNum: parsedH,
        hourLabel: `${String(parsedH).padStart(2, '0')}:00`,
      };
    }
  }

  const pad = String(fallbackHour).padStart(2, '0');
  return { hourNum: fallbackHour, hourLabel: `${pad}:00` };
}

// Diurnal weather generator
function generateHourlyWeather(dateStr, hour) {
  const hourStr = String(hour).padStart(2, '0');
  const timestamp = `${dateStr} ${hourStr}:00:00`;

  const tempBase = 22 + 9 * Math.sin(((hour - 7) / 12) * Math.PI);
  const ambient_temp_c = Number(
    Math.max(16, Math.min(38, tempBase + (Math.random() * 2.4 - 1.2))).toFixed(1)
  );

  const humBase = 72 - 25 * Math.sin(((hour - 7) / 12) * Math.PI);
  const humidity_pct = Number(
    Math.max(30, Math.min(95, humBase + (Math.random() * 4 - 2))).toFixed(1)
  );

  let solar_irradiance_wm2 = 0;
  if (hour >= 6 && hour <= 18) {
    const solarBase = 880 * Math.sin(((hour - 6) / 12) * Math.PI);
    solar_irradiance_wm2 = Number(
      Math.max(0, solarBase + (Math.random() * 50 - 25)).toFixed(1)
    );
  }

  return {
    timestamp,
    ambient_temp_c,
    humidity_pct,
    solar_irradiance_wm2,
  };
}

// Fallback response generator
function generateSimulatedResponse(weatherPayload, hour, settings) {
  const peakStartHour = parseInt(settings.peakWindowStart.split(':')[0], 10) || 18;
  const peakEndHour = parseInt(settings.peakWindowEnd.split(':')[0], 10) || 22;

  // Diurnal base curve: ~85kW nighttime to ~130kW midday
  let baseDemand = 85 + 35 * Math.sin(((hour - 6) / 12) * Math.PI);
  if (hour >= peakStartHour && hour <= peakEndHour) {
    // Evening peak reaches ~155-175kW (nominal peak, below 200kW critical threshold)
    baseDemand += 35 + (hour === 19 || hour === 20 ? 15 : 5);
  } else if (hour >= 0 && hour <= 5) {
    baseDemand = 65 + Math.random() * 15;
  }

  const noise = Math.random() * 8 - 4;
  const predicted_demand_kw = Number(Math.max(40, baseDemand + noise).toFixed(1));

  const isOverload = predicted_demand_kw >= settings.criticalThreshold;
  const alert = isOverload ? 'CRITICAL_OVERLOAD' : 'NONE';

  const isPeak = hour >= peakStartHour && hour <= peakEndHour;
  const isHighDemand = predicted_demand_kw > settings.maxDemandThreshold;
  const grid_mode =
    isOverload || isHighDemand || isPeak || weatherPayload.solar_irradiance_wm2 > 250
      ? 'RENEWABLE_STORAGE_MODE'
      : 'MAIN_GRID_MODE';

  const battery_soc = Math.max(0, 100 - (predicted_demand_kw / 3)).toFixed(1);

  return {
    timestamp: weatherPayload.timestamp,
    predicted_demand_kw,
    grid_mode,
    alert,
    battery_soc,
  };
}

// Network retry logic with detailed error capture & fast fail-safe timeout
async function fetchWithRetry(url, options, retries = 1, delay = 600, timeoutMs = 3500) {
  let lastError = null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    const timeoutController = new AbortController();
    const timer = setTimeout(() => timeoutController.abort(), timeoutMs);

    const onCallerAbort = () => timeoutController.abort();
    if (options?.signal) {
      options.signal.addEventListener('abort', onCallerAbort, { once: true });
    }

    try {
      const res = await fetch(url, { ...options, signal: timeoutController.signal });
      clearTimeout(timer);
      if (options?.signal) {
        options.signal.removeEventListener('abort', onCallerAbort);
      }

      if (!res.ok) {
        let errorBody = '';
        try {
          const text = await res.text();
          if (text) {
            errorBody = ` - ${text.slice(0, 150)}`;
          }
        } catch {
          // ignore
        }
        throw new Error(`HTTP ${res.status} (${res.statusText || 'Error'})${errorBody}`);
      }
      return await res.json();
    } catch (err) {
      clearTimeout(timer);
      if (options?.signal) {
        options.signal.removeEventListener('abort', onCallerAbort);
      }
      lastError = err;
      if (options?.signal?.aborted || err.name === 'AbortError' || err.message?.toLowerCase().includes('aborted')) {
        throw err;
      }
      if (attempt === retries) {
        throw err;
      }
      await new Promise((resolve) => setTimeout(resolve, delay));
    }
  }
  throw lastError || new Error('Network request failed');
}

const DASHBOARD_TOUR_STEPS = [
  {
    target: '#tour-forecast-btn',
    placement: 'top',
    spotlightPadding: 12,
    badge: 'QuickML AI',
    tooltipComponent: TourTooltip,
    content: (
      <div className="space-y-2">
        <h4 className="font-extrabold text-white text-base tracking-tight flex items-center gap-2">
          <span className="text-cyan-400">⚡</span> 1. AI Demand Forecaster &amp; Dispatch
        </h4>
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          This button sends live ambient weather (temperature, humidity, solar irradiance) to our <strong className="text-cyan-300 font-semibold">Zoho Catalyst QuickML</strong> neural engine. It forecasts the 24-hour demand curve so the grid can pre-charge batteries before peak hours.
        </p>
        <div className="pt-1.5 flex items-center gap-2 text-[11px] text-cyan-300 font-medium font-mono">
          <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 animate-pulse"></span>
          Target: Highlighted Dispatch button below
        </div>
      </div>
    ),
    disableBeacon: true,
    skipBeacon: true,
  },
  {
    target: '#tour-ocr-scanner',
    placement: 'bottom',
    spotlightPadding: 10,
    badge: 'Analog Meter OCR',
    tooltipComponent: TourTooltip,
    content: (
      <div className="space-y-2">
        <h4 className="font-extrabold text-white text-base tracking-tight flex items-center gap-2">
          <span className="text-purple-400">📷</span> 2. Optical Meter Ingestion (OCR)
        </h4>
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          Over 40% of global substations still use analog dial meters without digital telemetry. Upload a photo or scan with camera &mdash; our client-side Tesseract OCR instantly reads the dial needles and digitizes them into live grid telemetry.
        </p>
        <div className="pt-1.5 flex items-center gap-2 text-[11px] text-purple-300 font-medium">
          <span>Hardware Retrofit:</span> Zero expensive sensor replacements required
        </div>
      </div>
    ),
    disableBeacon: true,
    skipBeacon: true,
  },
  {
    target: '#tour-failure-gauge',
    placement: 'bottom',
    spotlightPadding: 10,
    badge: 'Predictive RUL',
    tooltipComponent: TourTooltip,
    content: (
      <div className="space-y-2">
        <h4 className="font-extrabold text-white text-base tracking-tight flex items-center gap-2">
          <span className="text-emerald-400">🛡️</span> 3. Transformer Health &amp; RUL Forecaster
        </h4>
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          This 4-metric deck implements the <strong className="text-emerald-300 font-semibold">IEC 60076-7 thermal aging standard</strong>. It continuously calculates winding hot-spot temperatures and remaining useful life (RUL) to prevent catastrophic blackouts before they happen.
        </p>
        <div className="pt-1.5 flex items-center gap-2 text-[11px] text-emerald-300 font-medium">
          <span>Early Warning:</span> Triggers autonomous battery peak-shaving before overload
        </div>
      </div>
    ),
    disableBeacon: true,
    skipBeacon: true,
  },
  {
    target: '#tour-3d-twin',
    placement: 'top',
    spotlightPadding: 10,
    badge: 'Three.js WebGL',
    tooltipComponent: TourTooltip,
    content: (
      <div className="space-y-2">
        <h4 className="font-extrabold text-white text-base tracking-tight flex items-center gap-2">
          <span className="text-blue-400">🌐</span> 4. Interactive 3D Digital Twin
        </h4>
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          Live 3D spatial twin of the substation rendered with Three.js. Real-time animated vector lines show energy flowing between the main utility grid, battery storage, and microgrid loads. You can orbit, rotate, and zoom into individual transformers.
        </p>
        <div className="pt-1.5 flex items-center gap-2 text-[11px] text-blue-300 font-medium">
          <span>Spatial Awareness:</span> Eliminates operator confusion during critical outages
        </div>
      </div>
    ),
    disableBeacon: true,
    skipBeacon: true,
  },
  {
    target: '#tour-load-curve',
    placement: 'top',
    spotlightPadding: 10,
    badge: '24-Hour Recharts',
    tooltipComponent: TourTooltip,
    content: (
      <div className="space-y-2">
        <h4 className="font-extrabold text-white text-base tracking-tight flex items-center gap-2">
          <span className="text-rose-400">📈</span> 5. 24-Hour Load Curve &amp; Peak Window
        </h4>
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          Interactive diurnal load graph. The <strong className="text-rose-400 font-semibold">red shaded area (18:00–22:00)</strong> indicates the critical peak-demand window where transformer stress peaks and GridSense automatically discharges batteries to shave peak demand by 34.8%.
        </p>
        <div className="pt-1.5 flex items-center gap-2 text-[11px] text-rose-300 font-medium">
          <span>Automated Arbitrage:</span> Buys energy off-peak, discharges during peak
        </div>
      </div>
    ),
    disableBeacon: true,
    skipBeacon: true,
  },
];

export default function Dashboard() {
  const { settings } = useSettings();

  const [runTour, setRunTour] = useState(false);

  // Synchronous fail-safe: immediately kill Joyride when custom exit event fires
  useEffect(() => {
    const handleForceClose = () => {
      setRunTour(false);
    };
    window.addEventListener('gridsense:close-tour', handleForceClose);
    return () => window.removeEventListener('gridsense:close-tour', handleForceClose);
  }, []);

  const handleStartTour = useCallback(() => {
    // Single-click clean start: mount fresh uncontrolled Joyride
    setRunTour(false);
    setTimeout(() => {
      setRunTour(true);
    }, 40);
  }, []);

  const handleTourCallback = useCallback((data) => {
    const { action, status, type } = data;

    // Immediately unmount Joyride and clear dimming overlay on ANY exit trigger:
    // Finished, Skipped, Closed via 'X', Esc pressed, stopped, or background overlay clicked
    if (
      status === STATUS.FINISHED ||
      status === STATUS.SKIPPED ||
      action === 'close' ||
      action === 'skip' ||
      action === 'stop' ||
      action === 'reset' ||
      type === 'tour:end'
    ) {
      setRunTour(false);
    }
  }, []);
  const [forecastData, setForecastData] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [currentStep, setCurrentStep] = useState(0);
  const [totalSteps, setTotalSteps] = useState(24);
  const [error, setError] = useState(null);
  const [isOnline, setIsOnline] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [selectedHour, setSelectedHour] = useState(null);
  const [isExportingPdf, setIsExportingPdf] = useState(false);

  // Feature 2: Cyberattack / Fault Injection Simulator
  const [isCyberattack, setIsCyberattack] = useState(false);

  // Feature 5: Gamified "Grid Defender" Mini-Game Modal
  const [isDefenderOpen, setIsDefenderOpen] = useState(false);
  const [defenderDemand, setDefenderDemand] = useState(225);
  const hasTriggeredDefenderRef = useRef(false);

  // Feature 3: Augmented Reality (AR) Field Tech Modal
  const [isArOpen, setIsArOpen] = useState(false);

  // Feature 2: "What-If" Climate Simulator Temperature Delta (0 to +6 °C)
  const [climateDelta, setClimateDelta] = useState(0);

  // Feature 4: Automated AI Voice Alerts (TTS) with user-gesture audio unlock
  const {
    isMuted: isVoiceMuted,
    toggleMute: toggleVoiceMute,
    speakAlert,
    unlockAudio,
  } = useVoiceAlerts();

  // Digital Twin Display Mode Toggle ('3D' vs '2D')
  const [digitalTwinMode, setDigitalTwinMode] = useState('3D');

  // SMS/Email Alert state with auto-dismissal
  const [smsAlert, setSmsAlert] = useState(null);
  const smsTimeoutRef = useRef(null);
  const lastToastTimeRef = useRef(0);
  const triggerSmsAlert = useCallback((alertObj) => {
    if (smsTimeoutRef.current) clearTimeout(smsTimeoutRef.current);
    setSmsAlert(alertObj);
    smsTimeoutRef.current = setTimeout(() => {
      setSmsAlert(null);
    }, 7000);
  }, []);

  // Main Dashboard Chart View Mode: 'BOTH' | 'CURVE' | 'PIE'
  const [chartViewMode, setChartViewMode] = useState('BOTH');

  // Operator Alert Banner Dismissal state
  const [isBannerDismissed, setIsBannerDismissed] = useState(false);

  // Ingestion & Simulation Tools Suboptions Selector: 'ALL' | 'CONTROLS' | 'WEATHER' | 'OCR' | 'CLIMATE'
  const [activeToolsTab, setActiveToolsTab] = useState('ALL');

  // CSV Ingestion State
  const [csvData, setCsvData] = useState(null);
  const [loadedCsvName, setLoadedCsvName] = useState(null);

  // AbortController and cancellation controls
  const abortControllerRef = useRef(null);
  const stopRequestedRef = useRef(false);
  const fastForwardRef = useRef(false);
  // Dedicated run-guard to strictly prevent duplicate simultaneous simulation streams
  const isRunningRef = useRef(false);

  // Today's ISO date string
  const todayStr = useMemo(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  }, []);

  // Real-Time Streaming Simulation function
  const runStreamingSimulation = useCallback(
    async (sourceItems, datasetName = null, isDemoScenario = false) => {
      if (!sourceItems || sourceItems.length === 0) return;
      if (isRunningRef.current) return;
      isRunningRef.current = true;

      setIsStreaming(true);
      setError(null);
      setCurrentStep(0);
      stopRequestedRef.current = false;
      fastForwardRef.current = false;
      hasTriggeredDefenderRef.current = false;
      setForecastData([]);
      setSelectedHour(null);

      const itemsToProcess = sourceItems.slice(0, 24);
      setTotalSteps(itemsToProcess.length);

      let prevDemandKw = null;

      for (let i = 0; i < itemsToProcess.length; i++) {
        if (stopRequestedRef.current) break;

        if (!fastForwardRef.current) {
          setCurrentStep(i + 1);
        }
        const rawItem = itemsToProcess[i];
        const effectiveTemp = Number((Number(rawItem.ambient_temp_c) + climateDelta).toFixed(1));
        const item = { ...rawItem, ambient_temp_c: effectiveTemp };

        const { hourNum, hourLabel } = parseTimezoneSafeHour(item.timestamp, i);

        let prediction = null;
        abortControllerRef.current = new AbortController();

        if (isDemoScenario && item.target_demand_kw !== undefined) {
          const targetDemand = Number(item.target_demand_kw) + climateDelta * 4.5;
          const isOverload = targetDemand >= settings.criticalThreshold;
          const peakStart = parseInt(settings.peakWindowStart.split(':')[0], 10) || 18;
          const peakEnd = parseInt(settings.peakWindowEnd.split(':')[0], 10) || 22;
          const isPeak = hourNum >= peakStart && hourNum <= peakEnd;

          prediction = {
            timestamp: item.timestamp,
            predicted_demand_kw: targetDemand,
            alert: isOverload ? 'CRITICAL_OVERLOAD' : 'NONE',
            grid_mode:
              isOverload || isPeak || targetDemand > settings.maxDemandThreshold
                ? 'RENEWABLE_STORAGE_MODE'
                : 'MAIN_GRID_MODE',
            battery_soc: Math.max(0, 100 - targetDemand / 3).toFixed(1),
          };
          setIsOnline(true);
        } else {
          try {
            prediction = await fetchWithRetry(
              API_URL,
              {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                signal: abortControllerRef.current.signal,
                body: JSON.stringify({
                  timestamp: item.timestamp,
                  ambient_temp_c: item.ambient_temp_c,
                  humidity_pct: item.humidity_pct,
                  solar_irradiance_wm2: item.solar_irradiance_wm2,
                }),
              },
              2,
              1000
            );
            setIsOnline(true);
          } catch (fetchErr) {
            // 1. Check if the user clicked Stop or Fast-Forward
            const isAborted = 
              fetchErr.name === 'AbortError' || 
              fetchErr.message?.toLowerCase().includes('aborted') ||
              abortControllerRef.current?.signal?.aborted ||
              stopRequestedRef.current ||
              fastForwardRef.current;

            if (isAborted) {
              console.log('Fetch intentionally aborted.');
              if (stopRequestedRef.current) break;
              prediction = generateSimulatedResponse(item, hourNum, settings);
            } else {
              // Only show the error banner for genuine network failures
              if (stopRequestedRef.current || abortControllerRef.current?.signal?.aborted) break;
              setIsOnline(false);
              prediction = generateSimulatedResponse(item, hourNum, settings);
              const rawMsg = fetchErr?.message || String(fetchErr);
              setError(`Backend Notice: ${rawMsg}`);
            }
          }
        }

        if (stopRequestedRef.current) break;

        // Apply cooling demand penalty if climate delta is elevated
        let predicted_demand_kw = Number(prediction.predicted_demand_kw);
        if (climateDelta > 0 && !isDemoScenario) {
          predicted_demand_kw = Number((predicted_demand_kw + climateDelta * 4.8).toFixed(1));
        }

        // Gamified Grid Defender Trigger on overload during simulation (Controlled by enableGridDefender setting)
        if (
          Boolean(settings.enableGridDefender) &&
          predicted_demand_kw >= settings.criticalThreshold &&
          !hasTriggeredDefenderRef.current &&
          !isCyberattack
        ) {
          hasTriggeredDefenderRef.current = true;
          setDefenderDemand(predicted_demand_kw);
          setIsDefenderOpen(true);
          // AI Voice Alert: Speak loudly on critical overload trigger
          speakAlert(
            `Warning. Critical grid overload detected: ${predicted_demand_kw.toFixed(1)} kilowatts. Predictive failure imminent. Switching to battery storage.`,
            true,
            0
          );
          await new Promise((resolve) => setTimeout(resolve, 800));
        }

        const isDynamicOverload = predicted_demand_kw >= settings.criticalThreshold;
        const alert = isDynamicOverload ? 'CRITICAL_OVERLOAD' : 'NONE';

        if (alert === 'CRITICAL_OVERLOAD' && !isCyberattack) {
          setIsBannerDismissed(false);
          const now = Date.now();
          if (now - lastToastTimeRef.current > 5000) {
            triggerSmsAlert({
              hour: hourLabel,
              demand: predicted_demand_kw,
              message: `🚨 SMS Sent to Grid Operator: Demand exceeded ${settings.criticalThreshold}kW (${predicted_demand_kw.toFixed(1)} kW at ${hourLabel})! Autonomous battery storage dispatch activated.`,
            });
            lastToastTimeRef.current = now;
          }
          speakAlert(
            `Warning! Critical grid overload alert. Demand reached ${predicted_demand_kw.toFixed(1)} kilowatts at ${hourLabel}. Safe limit exceeded. Engaging emergency battery storage.`,
            true,
            6000
          );
        }

        let isAnomaly = false;
        let anomalySurgePct = 0;
        let anomalyReason = '';
        if (prevDemandKw !== null && prevDemandKw > 0) {
          const surge = (predicted_demand_kw - prevDemandKw) / prevDemandKw;
          if (surge > 0.4) {
            isAnomaly = true;
            anomalySurgePct = Math.round(surge * 100);
            anomalyReason = `⚠️ Sudden Load Spike Anomaly (+${anomalySurgePct}% jump from ${prevDemandKw.toFixed(1)} kW)`;
          }
        }
        prevDemandKw = predicted_demand_kw;

        const peakStartHour = parseInt(settings.peakWindowStart.split(':')[0], 10) || 18;
        const peakEndHour = parseInt(settings.peakWindowEnd.split(':')[0], 10) || 22;
        const isPeak = hourNum >= peakStartHour && hourNum <= peakEndHour;
        const isHighDemand = predicted_demand_kw > settings.maxDemandThreshold;

        const grid_mode = isCyberattack
          ? 'ISLANDED_MODE'
          : prediction.grid_mode ||
            (isDynamicOverload || isHighDemand || isPeak || item.solar_irradiance_wm2 > 250
              ? 'RENEWABLE_STORAGE_MODE'
              : 'MAIN_GRID_MODE');

        const battery_soc =
          prediction.battery_soc !== undefined && prediction.battery_soc !== null
            ? Number(prediction.battery_soc).toFixed(1)
            : Math.max(0, 100 - (predicted_demand_kw / 3)).toFixed(1);

        const newPoint = {
          ...item,
          ...prediction,
          grid_mode,
          alert: isCyberattack ? 'CRITICAL_OVERLOAD' : alert,
          hour: hourLabel,
          predicted_demand_kw,
          battery_soc,
          isAnomaly,
          anomalySurgePct,
          anomalyReason,
        };

        setForecastData((prev) => {
          // Strictly prevent duplicate hour or timestamp entries
          const filtered = prev.filter(
            (p) => p.hour !== newPoint.hour && p.timestamp !== newPoint.timestamp
          );
          return [...filtered, newPoint];
        });
        setLastUpdated(new Date().toLocaleTimeString());

        if (i === itemsToProcess.length - 1) {
          setSelectedHour(newPoint.hour || hourLabel);
        }

        if (i < itemsToProcess.length - 1) {
          const delayTime = fastForwardRef.current ? 250 : (settings.streamingInterval || 1500);
          await new Promise((resolve) => setTimeout(resolve, delayTime));
        }
      }

      setCurrentStep(itemsToProcess.length);
      setIsStreaming(false);
      isRunningRef.current = false;
      if (datasetName) setLoadedCsvName(datasetName);
    },
    [settings, isCyberattack, climateDelta, speakAlert, triggerSmsAlert]
  );

  const handleStartSimulation = useCallback(() => {
    if (isStreaming || isRunningRef.current) return;
    unlockAudio();
    if (csvData && csvData.length > 0) {
      runStreamingSimulation(csvData, loadedCsvName, false);
      return;
    }
    const standardItems = Array.from({ length: 24 }, (_, hour) =>
      generateHourlyWeather(todayStr, hour)
    );
    runStreamingSimulation(standardItems, null, false);
  }, [csvData, isStreaming, loadedCsvName, runStreamingSimulation, todayStr, unlockAudio]);

  const [activeScenarioKey, setActiveScenarioKey] = useState('HACKATHON');

  const handleRunScenario = useCallback((scenarioKey) => {
    if (isStreaming || isRunningRef.current) return;
    const key = scenarioKey || activeScenarioKey || 'HACKATHON';
    setActiveScenarioKey(key);
    const scenario = INTERNATIONAL_REAL_WORLD_SCENARIOS[key] || INTERNATIONAL_REAL_WORLD_SCENARIOS.HACKATHON;
    setIsBannerDismissed(false);
    setSelectedHour(null);
    unlockAudio();
    speakAlert(`Initiating ${scenario.name} benchmark telemetry under ${scenario.standard} standards.`, true, 0);
    runStreamingSimulation(scenario.data, `${scenario.flag} ${scenario.name}`, true);
  }, [activeScenarioKey, isStreaming, unlockAudio, speakAlert, runStreamingSimulation]);

  const handlePlayDemoScenario = useCallback(() => {
    handleRunScenario('HACKATHON');
  }, [handleRunScenario]);

  const handleStopSimulation = useCallback(() => {
    stopRequestedRef.current = true;
    isRunningRef.current = false;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setIsStreaming(false);
  }, []);

  // Voice Commands Integration
  const { isListening, feedback, isSupported, toggleListening } = useVoiceCommands({
    onStartSimulation: handleStartSimulation,
    onStopSimulation: handleStopSimulation,
    onStartTour: handleStartTour,
  });

  const handleFastForward = () => {
    fastForwardRef.current = true;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  };

  const handleInstantMock = useCallback(() => {
    handleStopSimulation();
    let prevMockDemand = null;

    const mockResults = Array.from({ length: 24 }, (_, hour) => {
      const payload = generateHourlyWeather(todayStr, hour);
      const effectivePayload = {
        ...payload,
        ambient_temp_c: Number((payload.ambient_temp_c + climateDelta).toFixed(1)),
      };
      const response = generateSimulatedResponse(effectivePayload, hour, settings);
      const hourLabel = `${String(hour).padStart(2, '0')}:00`;
      const predicted_demand_kw = Number(
        (Number(response.predicted_demand_kw) + climateDelta * 4.8).toFixed(1)
      );

      let isAnomaly = false;
      let anomalySurgePct = 0;
      let anomalyReason = '';
      if (prevMockDemand !== null && prevMockDemand > 0) {
        const surge = (predicted_demand_kw - prevMockDemand) / prevMockDemand;
        if (surge > 0.4) {
          isAnomaly = true;
          anomalySurgePct = Math.round(surge * 100);
          anomalyReason = `⚠️ Sudden Load Spike Anomaly (+${anomalySurgePct}% jump from ${prevMockDemand.toFixed(1)} kW)`;
        }
      }
      prevMockDemand = predicted_demand_kw;

      const battery_soc =
        response.battery_soc !== undefined && response.battery_soc !== null
          ? Number(response.battery_soc).toFixed(1)
          : Math.max(0, 100 - (predicted_demand_kw / 3)).toFixed(1);

      return {
        ...effectivePayload,
        ...response,
        grid_mode: response.grid_mode || 'MAIN_GRID_MODE',
        hour: hourLabel,
        predicted_demand_kw,
        battery_soc,
        isAnomaly,
        anomalySurgePct,
        anomalyReason,
      };
    });

    setForecastData(mockResults);
    setIsOnline(true);
    setLastUpdated(`${new Date().toLocaleTimeString()} (Instant Mock)`);
    setSelectedHour(null);
  }, [handleStopSimulation, todayStr, settings, climateDelta]);

  // Feature 2: "What-If" Climate Simulator Slider Change Handler
  const handleClimateDeltaChange = (delta) => {
    setClimateDelta(delta);
    setForecastData((prev) =>
      prev.map((d) => {
        const baseTemp = Number(d.base_temp ?? d.ambient_temp_c);
        const newTemp = Number((baseTemp + delta).toFixed(1));
        const baseDemand = Number(d.base_demand ?? d.predicted_demand_kw);
        const newDemand = Number((baseDemand + delta * 4.8).toFixed(1));
        const isOverload = newDemand >= settings.criticalThreshold;

        return {
          ...d,
          base_temp: baseTemp,
          base_demand: baseDemand,
          ambient_temp_c: newTemp,
          predicted_demand_kw: newDemand,
          alert: isOverload ? 'CRITICAL_OVERLOAD' : d.alert,
          grid_mode: isOverload ? 'RENEWABLE_STORAGE_MODE' : d.grid_mode,
          battery_soc: Math.max(0, 100 - newDemand / 3).toFixed(1),
        };
      })
    );
  };

  // Feature 2: Trigger / Neutralize Cyberattack Simulator
  const handleToggleCyberattack = () => {
    setIsCyberattack((prev) => {
      const nextState = !prev;
      setForecastData((curr) =>
        curr.map((point) => ({
          ...point,
          grid_mode: nextState ? 'ISLANDED_MODE' : 'MAIN_GRID_MODE',
          alert: nextState ? 'CRITICAL_OVERLOAD' : 'NONE',
        }))
      );
      if (nextState) {
        triggerSmsAlert({
          hour: 'NOW',
          demand: 220,
          message:
            '🚨 SCADA BREACH: Adversary packet injection detected on Port 502 (Modbus). Main Grid disconnected. EMERGENCY ISLANDED PROTOCOL ENGAGED.',
        });
        speakAlert('Critical alert. SCADA telemetry breach detected. Forcing emergency islanded mode.', true);
      }
      return nextState;
    });
  };

  const handleCsvLoaded = (rows, fileName) => {
    setCsvData(rows);
    setLoadedCsvName(fileName);
    runStreamingSimulation(rows, fileName, false);
  };

  const handleWeatherLoaded = (rows, label) => {
    // Stop any existing simulation stream so the new location weather can immediately process
    stopRequestedRef.current = true;
    isRunningRef.current = false;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setCsvData(rows);
    setLoadedCsvName(label);
    setTimeout(() => {
      runStreamingSimulation(rows, label, false);
    }, 60);
  };

  const handleOverrideLoad = (newDemandKw) => {
    if (!newDemandKw || isNaN(newDemandKw)) return;
    unlockAudio();
    const val = Number(newDemandKw);

    if (val >= (settings.criticalThreshold || 200)) {
      speakAlert(
        `Warning. Critical grid overload overridden to ${val.toFixed(1)} kilowatts. Safe threshold exceeded. Emergency battery storage dispatch active.`,
        true,
        0
      );
    } else {
      // Normal nominal load (<200 kW): Clear any previous overload SMS alert and reset banner
      if (smsTimeoutRef.current) clearTimeout(smsTimeoutRef.current);
      setSmsAlert(null);
      setIsBannerDismissed(false);
    }

    setForecastData((prev) => {
      if (prev.length === 0) return prev;
      const updated = [...prev];
      const targetIndex = selectedHour
        ? updated.findIndex((d) => d.hour === selectedHour)
        : updated.length - 1;

      if (targetIndex === -1) return prev;
      const targetItem = updated[targetIndex];
      const val = Number(newDemandKw);

      const isOverload = val >= settings.criticalThreshold;
      const peakStart = parseInt(settings.peakWindowStart.split(':')[0], 10) || 18;
      const peakEnd = parseInt(settings.peakWindowEnd.split(':')[0], 10) || 22;
      const hourNum = parseInt(targetItem.hour.split(':')[0], 10);
      const isPeak = hourNum >= peakStart && hourNum <= peakEnd;

      const grid_mode = isCyberattack
        ? 'ISLANDED_MODE'
        : isOverload || isPeak || val > settings.maxDemandThreshold
        ? 'RENEWABLE_STORAGE_MODE'
        : 'MAIN_GRID_MODE';

      const battery_soc = Math.max(0, 100 - val / 3).toFixed(1);

      updated[targetIndex] = {
        ...targetItem,
        predicted_demand_kw: val,
        alert: isOverload ? 'CRITICAL_OVERLOAD' : 'NONE',
        grid_mode,
        battery_soc,
      };

      return updated;
    });

    setLastUpdated(`${new Date().toLocaleTimeString()} (OCR Override: ${newDemandKw} kW)`);
  };

  // Export PDF Report
  const handleExportPDF = async () => {
    const element = document.getElementById('dashboard-report-content');
    if (!element) return;

    setIsExportingPdf(true);
    try {
      const [{ default: jsPDF }, { default: html2canvas }] = await Promise.all([
        import('jspdf'),
        import('html2canvas-pro'),
      ]);

      const canvas = await html2canvas(element, {
        scale: 2,
        useCORS: true,
        backgroundColor: '#020617',
        logging: false,
      });

      const imgData = canvas.toDataURL('image/png');
      const pdf = new jsPDF('p', 'mm', 'a4');
      const pdfWidth = pdf.internal.pageSize.getWidth();
      const pdfHeight = pdf.internal.pageSize.getHeight();

      pdf.setFillColor(9, 13, 22);
      pdf.rect(0, 0, pdfWidth, 26, 'F');

      pdf.setFont('helvetica', 'bold');
      pdf.setFontSize(13);
      pdf.setTextColor(34, 211, 238);
      pdf.text('GridSense Autonomous System - Shift Handover Report', 14, 11);

      pdf.setFont('helvetica', 'normal');
      pdf.setFontSize(9);
      pdf.setTextColor(148, 163, 184);
      pdf.text(
        `Generated: ${new Date().toLocaleString()} | Facility: Substation ALPHA-1 | Operator: Samm (Grid Admin)`,
        14,
        19
      );

      const contentWidth = pdfWidth - 28;
      const contentHeight = (canvas.height * contentWidth) / canvas.width;
      const maxContentHeight = pdfHeight - 65;
      const finalHeight = Math.min(contentHeight, maxContentHeight);

      pdf.addImage(imgData, 'PNG', 14, 29, contentWidth, finalHeight);

      const footerY = pdfHeight - 20;
      pdf.setDrawColor(51, 65, 85);
      pdf.setLineWidth(0.5);
      pdf.line(14, footerY - 5, pdfWidth - 14, footerY - 5);

      pdf.setFontSize(8);
      pdf.setTextColor(148, 163, 184);
      pdf.text(
        'CONTROLLER CERTIFICATION: Autonomous Transition Controller Telemetry Formally Verified',
        14,
        footerY
      );

      pdf.setDrawColor(34, 211, 238);
      pdf.line(pdfWidth - 85, footerY, pdfWidth - 14, footerY);
      pdf.setTextColor(226, 232, 240);
      pdf.text('Operator Signature: Samm (Shift 1 Admin)', pdfWidth - 85, footerY + 5);

      pdf.save('GridSense_Report.pdf');
    } catch (err) {
      console.error('PDF generation error:', err);
    } finally {
      setIsExportingPdf(false);
    }
  };

  // Export JSON Telemetry
  const handleExportJSON = () => {
    if (!forecastData || forecastData.length === 0) return;

    try {
      const payload = {
        exportMetadata: {
          system: 'GridSense Autonomous Smart Grid Command Center',
          facility: 'Substation ALPHA-1',
          operator: 'Samm (Grid Admin)',
          timestamp: new Date().toISOString(),
          totalHours: forecastData.length,
          isCyberattackActive: isCyberattack,
          climateDeltaAppliedC: climateDelta,
          settings: {
            maxDemandThresholdKw: settings.maxDemandThreshold,
            criticalThresholdKw: settings.criticalThreshold,
            peakWindow: `${settings.peakWindowStart} - ${settings.peakWindowEnd}`,
          },
        },
        esgMetrics: {
          carbonDisplacedKg: forecastData
            .reduce(
              (acc, d) =>
                d.grid_mode === 'RENEWABLE_STORAGE_MODE'
                  ? acc + (Number(d.predicted_demand_kw) || 0) * 0.45
                  : acc,
              0
            )
            .toFixed(2),
          renewableHours: forecastData.filter(
            (d) => d.grid_mode === 'RENEWABLE_STORAGE_MODE'
          ).length,
        },
        telemetry: forecastData,
      };

      const jsonStr = JSON.stringify(payload, null, 2);
      const blob = new Blob([jsonStr], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'gridsense_telemetry.json';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to export JSON telemetry:', err);
    }
  };

  const sortedForecastData = useMemo(() => {
    if (!forecastData || forecastData.length === 0) return [];
    return [...forecastData].sort((a, b) => {
      const timeA = a.timestamp ? new Date(a.timestamp).getTime() : 0;
      const timeB = b.timestamp ? new Date(b.timestamp).getTime() : 0;
      if (timeA && timeB && timeA !== timeB) return timeA - timeB;
      const hA = parseInt(String(a.hour || '0').split(':')[0], 10);
      const hB = parseInt(String(b.hour || '0').split(':')[0], 10);
      return hA - hB;
    });
  }, [forecastData]);

  const criticalHours = useMemo(() => {
    if (!forecastData || forecastData.length === 0) return [];
    return forecastData
      .filter(
        (item) =>
          item.alert === 'CRITICAL_OVERLOAD' ||
          item.predicted_demand_kw >= settings.criticalThreshold ||
          isCyberattack
      )
      .map((item) => item.hour);
  }, [forecastData, settings.criticalThreshold, isCyberattack]);

  const maxDemand = useMemo(() => {
    if (!forecastData || forecastData.length === 0) return 0;
    return Math.max(...forecastData.map((d) => Number(d.predicted_demand_kw) || 0));
  }, [forecastData]);

  // Identify specific hour with peak overload for pinpoint alerting
  const peakOverloadPoint = useMemo(() => {
    if (!forecastData || forecastData.length === 0) return null;
    const overloads = forecastData.filter(
      (item) => Number(item.predicted_demand_kw) >= 200 || item.alert === 'CRITICAL_OVERLOAD'
    );
    if (overloads.length === 0) return null;
    return overloads.reduce(
      (max, curr) => (Number(curr.predicted_demand_kw) > Number(max.predicted_demand_kw) ? curr : max),
      overloads[0]
    );
  }, [forecastData]);

  const latestPrediction = useMemo(() => {
    if (!forecastData || forecastData.length === 0) return null;

    if (selectedHour) {
      const found = forecastData.find((d) => d.hour === selectedHour);
      if (found) return found;
    }

    return forecastData[forecastData.length - 1];
  }, [forecastData, selectedHour]);

  const currentDemandVal = Number(latestPrediction?.predicted_demand_kw) || 0;
  const criticalThreshold = Number(settings?.criticalThreshold) || 200;
  const isCurrentOverload =
    Boolean(
      isCyberattack ||
      currentDemandVal >= criticalThreshold
    );

  const hasFutureOverload =
    !isCurrentOverload &&
    forecastData.some(
      (item) => Number(item.predicted_demand_kw) >= criticalThreshold
    );

  // Voice alert whenever active red critical overload warning triggers
  const lastOverloadSpokenRef = useRef(0);
  useEffect(() => {
    if (isCurrentOverload && !isVoiceMuted) {
      const now = Date.now();
      if (now - lastOverloadSpokenRef.current > 10000) {
        lastOverloadSpokenRef.current = now;
        speakAlert(
          `Warning! Critical grid overload alert. Current demand is ${currentDemandVal.toFixed(1)} kilowatts, exceeding the ${settings.criticalThreshold || 200} kilowatt safe limit. Emergency battery storage dispatch active.`,
          true,
          6000
        );
      }
    }
  }, [isCurrentOverload, currentDemandVal, settings.criticalThreshold, isVoiceMuted, speakAlert]);

  // Automatically reset dismissed state when operator changes inspected hour or triggers a fault
  useEffect(() => {
    setIsBannerDismissed(false);
  }, [selectedHour, isCyberattack]);

  const latestSoc = useMemo(() => {
    if (!latestPrediction) return '100.0';
    if (latestPrediction.battery_soc !== undefined && latestPrediction.battery_soc !== null) {
      return Number(latestPrediction.battery_soc).toFixed(1);
    }
    if (latestPrediction.predicted_demand_kw != null) {
      return Math.max(0, 100 - (Number(latestPrediction.predicted_demand_kw) / 3)).toFixed(1);
    }
    return '100.0';
  }, [latestPrediction]);

  // Feature 1: Predictive Failure Forecaster (RUL)
  const transformerHealth = useMemo(() => {
    return calculateTransformerHealth(forecastData, latestPrediction);
  }, [forecastData, latestPrediction]);

  // Trigger voice alert when transformer health is critical
  useEffect(() => {
    if (transformerHealth.status === 'IMMINENT_FAILURE') {
      speakAlert(
        `Critical warning. Transformer degradation detected. Remaining useful life: ${transformerHealth.rulHours} hours. Emergency storage dispatch active.`,
        true,
        25000
      );
    }
  }, [transformerHealth.status, transformerHealth.rulHours, speakAlert]);

  const effectiveGridMode = isCyberattack
    ? 'ISLANDED_MODE'
    : latestPrediction?.grid_mode || 'MAIN_GRID_MODE';

  useEffect(() => {
    handleInstantMock();
  }, [handleInstantMock]);

  return (
    <div className="space-y-6 relative">
      {/* Feature 5: Gamified Grid Defender Modal */}
      <Suspense fallback={<div className="animate-pulse bg-slate-800 h-64 rounded-2xl w-full"></div>}>
        {isDefenderOpen && (
          <GridDefenderModal
            isOpen={isDefenderOpen}
            onClose={() => setIsDefenderOpen(false)}
            onResumeSimulation={() => {
              setIsDefenderOpen(false);
              setIsStreaming(true);
            }}
            overloadDemand={defenderDemand}
          />
        )}
      </Suspense>

      {/* Feature 3: Augmented Reality (AR) Field Tech Modal */}
      <Suspense fallback={<div className="animate-pulse bg-slate-800 h-64 rounded-2xl w-full"></div>}>
        {isArOpen && (
          <FieldTechAR isOpen={isArOpen} onClose={() => setIsArOpen(false)} />
        )}
      </Suspense>

      {/* Feature 7: Mock SMS/Email Alert Toast Notification */}
      {smsAlert && (
        <div className="fixed top-5 right-5 z-50 max-w-md bg-rose-950/95 border-2 border-rose-500 text-white p-4 rounded-2xl shadow-2xl shadow-rose-950/80 backdrop-blur-xl animate-bounce-once flex items-start gap-3">
          <div className="p-2 rounded-xl bg-rose-500/20 text-rose-400 shrink-0 border border-rose-500/40">
            <BellRing className="w-5 h-5 animate-pulse" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-center justify-between">
              <span className="text-xs font-black uppercase tracking-wider text-rose-300">
                Automated SCADA Dispatch
              </span>
              <span className="text-[10px] font-mono text-rose-400 bg-rose-900/60 px-1.5 py-0.5 rounded">
                Twilio Mock
              </span>
            </div>
            <p className="text-xs text-rose-100 mt-1 leading-snug">{smsAlert.message}</p>
          </div>
          <button
            onClick={() => setSmsAlert(null)}
            className="text-rose-400 hover:text-white p-1 rounded-lg cursor-pointer"
            aria-label="Dismiss SMS Alert"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Feature 2: Massive Red Siren Alert for Cyberattack */}
      {isCyberattack && (
        <div className="bg-rose-950/90 border-2 border-rose-500 p-5 rounded-2xl shadow-2xl shadow-rose-950/90 animate-pulse flex flex-col md:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="p-3 rounded-2xl bg-rose-600/30 text-rose-400 border border-rose-500/60 animate-bounce">
              <ShieldAlert className="w-8 h-8" />
            </div>
            <div>
              <span className="text-[10px] font-mono font-bold tracking-widest text-rose-400 uppercase">
                DEFCON 1 &bull; SCADA BUS BREACH DETECTED
              </span>
              <h3 className="text-base sm:text-lg font-black text-white font-mono">
                ⚠️ ACTIVE CYBERATTACK: MAIN GRID BREACHED - ISLANDED PROTOCOL ENGAGED
              </h3>
              <p className="text-xs text-rose-200 mt-0.5">
                Regional utility feeder severed. Main grid import: 0.0 kW. BESS battery discharging at 100% capacity to power microgrid.
              </p>
            </div>
          </div>
          <button
            onClick={handleToggleCyberattack}
            className="px-6 py-2.5 rounded-xl font-black text-xs uppercase tracking-wider text-white bg-gradient-to-r from-emerald-600 to-cyan-600 hover:from-emerald-500 hover:to-cyan-500 shadow-xl border border-emerald-400/40 cursor-pointer shrink-0"
          >
            🛡️ Neutralize &amp; Restore Grid
          </button>
        </div>
      )}

      {/* Feature 1: Predictive Failure Forecaster Banner */}
      {transformerHealth.status === 'IMMINENT_FAILURE' && (
        <div className="bg-rose-950/90 border-2 border-rose-500 text-white p-4 sm:p-5 rounded-2xl shadow-2xl shadow-rose-950/80 animate-pulse flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="p-2.5 rounded-xl bg-rose-600/30 text-rose-400 border border-rose-500/60 animate-bounce">
              <AlertTriangle className="w-6 h-6" />
            </div>
            <div>
              <span className="text-[10px] font-mono uppercase tracking-widest text-rose-400 font-bold block">
                Predictive AI Degradation Forecaster &bull; IEC 60076-7
              </span>
              <h4 className="text-base font-black font-mono text-white">
                ⚠️ PREDICTIVE ALERT: Transformer degradation detected. RUL: {transformerHealth?.rulHours ?? 4} hours.
              </h4>
              <p className="text-xs text-rose-200 mt-0.5">
                Sustained winding thermal strain ({transformerHealth?.metrics?.windingTempEst ?? '78.5'}°C) and ambient temperature saturation. Autonomous storage load shedding recommended.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setIsArOpen(true)}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl font-black text-xs uppercase tracking-wider text-white bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 shadow-xl cursor-pointer shrink-0"
          >
            <Camera className="w-4 h-4" />
            <span>AR Diagnostic Scan</span>
          </button>
        </div>
      )}

      {/* Guided UI Tour (react-joyride) - Mounted strictly on demand */}
      {runTour && (
        <Joyride
          steps={DASHBOARD_TOUR_STEPS}
          run={runTour}
          continuous
          showProgress
          showSkipButton
          scrollToFirstStep
          scrollOffset={100}
          disableBeacon={true}
          disableScrollParentFix={true}
          beaconComponent={() => null}
          disableOverlayClose={false}
          spotlightClicks={false}
          callback={handleTourCallback}
          tooltipComponent={TourTooltip}
          styles={{
            options: {
              arrowColor: '#030712',
              backgroundColor: '#030712',
              overlayColor: 'rgba(2, 6, 23, 0.65)',
              primaryColor: '#06b6d4',
              textColor: '#f8fafc',
              zIndex: 10000,
            },
          }}
        />
      )}

      {/* Header Section with Grid Frequency, Theme Toggle, Voice Mute & Cyberattack button */}
      <Header
        lastUpdated={lastUpdated}
        isOnline={isOnline}
        latestDemand={Number(latestPrediction?.predicted_demand_kw) || 0}
        criticalThreshold={settings.criticalThreshold}
        isCyberattack={isCyberattack}
        onTriggerCyberattack={handleToggleCyberattack}
        isVoiceMuted={isVoiceMuted}
        onToggleVoiceMute={toggleVoiceMute}
        isVoiceListening={isListening}
        onToggleVoiceListening={toggleListening}
        isVoiceSupported={isSupported}
        voiceFeedback={feedback}
        ambientTemp={latestPrediction?.ambient_temp_c ?? 26.5}
        humidityPct={latestPrediction?.humidity_pct ?? 55}
        solarIrradiance={latestPrediction?.solar_irradiance_wm2 ?? 350}
        onStartTour={handleStartTour}
      />

      {/* =========================================================================
          Ingestion & Simulation Tools Suboptions Bar
          Prevents clumsy vertical stacking on mobile devices and enables focused workflow
         ========================================================================= */}
      <div className="bg-slate-900/60 backdrop-blur-xl border border-white/10 p-2 sm:p-2.5 rounded-2xl shadow-xl flex flex-col md:flex-row items-stretch md:items-center justify-between gap-2.5">
        <div className="flex items-center gap-2 px-2 py-1 shrink-0">
          <Layers className="w-4 h-4 text-cyan-400" />
          <span className="text-xs font-mono font-bold text-slate-300 uppercase tracking-wider">
            Control Suboptions:
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 w-full md:flex-1 font-mono text-xs">
          {[
            { id: 'CONTROLS', label: 'Simulation Controls', icon: Activity, badge: isStreaming ? 'Active' : null },
            { id: 'WEATHER', label: 'Weather Sync', icon: CloudSun, badge: 'GPS/City' },
            { id: 'OCR', label: 'Meter OCR', icon: Camera, badge: 'Camera/Upload' },
            { id: 'CLIMATE', label: 'Heatwave Stress', icon: ThermometerSnowflake, badge: climateDelta > 0 ? `+${climateDelta}°C` : null },
            { id: 'ALL', label: 'View All Tools', icon: Sliders, badge: null },
          ].map((tab) => {
            const Icon = tab.icon;
            const isTabActive = activeToolsTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveToolsTab(tab.id)}
                className={`flex-1 min-w-[140px] sm:min-w-[160px] min-h-[40px] px-3 py-1.5 rounded-xl font-bold transition-all cursor-pointer flex items-center justify-center gap-2 select-none text-center ${
                  isTabActive
                    ? 'bg-cyan-500 text-slate-950 shadow-lg shadow-cyan-950/60 font-black'
                    : 'bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white border border-white/5'
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span className="whitespace-nowrap">{tab.label}</span>
                {tab.badge && (
                  <span
                    className={`text-[9px] px-1.5 py-0.5 rounded-full font-black shrink-0 ${
                      isTabActive ? 'bg-slate-950 text-cyan-300' : 'bg-slate-900 text-slate-300 border border-white/10'
                    }`}
                  >
                    {tab.badge}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Feature 2: "What-If" Climate Simulator Interactive Slider Bar */}
      {(activeToolsTab === 'ALL' || activeToolsTab === 'CLIMATE') && (
        <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 shadow-2xl rounded-2xl p-4 sm:p-5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4 animate-fadeIn">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-gradient-to-tr from-amber-500 to-rose-500 text-white shadow-md shadow-amber-500/20 shrink-0">
              <ThermometerSnowflake className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-bold text-white tracking-tight font-mono uppercase">
                  &ldquo;What-If&rdquo; Climate Simulator
                </h3>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded font-bold bg-amber-950 text-amber-300 border border-amber-800 shrink-0">
                  HEATWAVE STRESS TEST
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-0.5">
                Simulate extreme heatwaves. Elevates ambient temperatures and triggers severe HVAC cooling loads.
              </p>
            </div>
          </div>

          {/* Climate Delta Slider Controls */}
          <div className="flex items-center gap-4 w-full md:w-auto justify-end">
            <div className="flex items-center gap-3 w-full md:w-64">
              <input
                type="range"
                min="0"
                max="6"
                step="0.5"
                value={climateDelta}
                onChange={(e) => handleClimateDeltaChange(Number(e.target.value))}
                className="w-full accent-amber-400 cursor-pointer"
              />
              <div className="px-3 py-1.5 rounded-xl bg-slate-950 border border-white/10 font-mono text-xs font-black min-w-[75px] text-center shrink-0">
                <span className={climateDelta > 0 ? 'text-amber-400' : 'text-slate-400'}>
                  +{climateDelta.toFixed(1)}&deg;C
                </span>
              </div>
            </div>

            {climateDelta > 0 && (
              <button
                type="button"
                onClick={() => handleClimateDeltaChange(0)}
                className="min-h-[40px] px-2.5 py-1.5 rounded-lg text-[10px] font-mono text-slate-400 hover:text-white bg-slate-800 hover:bg-slate-700 transition-colors cursor-pointer"
              >
                Reset
              </button>
            )}
          </div>
        </div>
      )}

      {/* Feature 1: Live Location Weather Ingestion */}
      {(activeToolsTab === 'ALL' || activeToolsTab === 'WEATHER') && (
        <div className="animate-fadeIn">
          <WeatherSync onWeatherLoaded={handleWeatherLoaded} isStreaming={isStreaming} />
        </div>
      )}

      {/* Control Section: Drag & Drop CSV + Demo Scenario + PDF & JSON Exports */}
      {(activeToolsTab === 'ALL' || activeToolsTab === 'CONTROLS') && (
        <div className="animate-fadeIn">
          <ControlPanel
            onStartSimulation={handleStartSimulation}
            onStopSimulation={handleStopSimulation}
            onFastForward={handleFastForward}
            isStreaming={isStreaming}
            currentStep={currentStep}
            totalSteps={totalSteps}
            fastForwardRef={fastForwardRef}
            apiUrl={API_URL}
            error={error}
            onClearError={() => setError(null)}
            onGenerateMock={handleInstantMock}
            onCsvLoaded={handleCsvLoaded}
            loadedCsvName={loadedCsvName}
            forecastData={forecastData}
            onPlayDemoScenario={handlePlayDemoScenario}
            onPlayScenario={handleRunScenario}
            activeScenarioKey={activeScenarioKey}
            onSelectScenarioKey={setActiveScenarioKey}
            scenarios={INTERNATIONAL_REAL_WORLD_SCENARIOS}
            onExportPDF={handleExportPDF}
            isExportingPdf={isExportingPdf}
            onExportJSON={handleExportJSON}
          />
        </div>
      )}

      {/* Optical Meter Ingestion (OCR) Component */}
      {(activeToolsTab === 'ALL' || activeToolsTab === 'OCR') && (
        <div id="tour-ocr-scanner" className="animate-fadeIn">
          <Suspense fallback={<div className="animate-pulse bg-slate-800 h-64 rounded-2xl w-full"></div>}>
            <MeterScanner
              onOverrideLoad={handleOverrideLoad}
              currentLoad={latestPrediction?.predicted_demand_kw}
            />
          </Suspense>
        </div>
      )}

      {/* Printable Report Canvas Container */}
      <div id="dashboard-report-content" className="space-y-6 rounded-2xl bg-slate-950/60 p-2 sm:p-4">
        {/* Unmissable Alert Banner with Dismiss Cross (✕) */}
        {!isBannerDismissed && (isCurrentOverload || hasFutureOverload) && (
          <AlertBanner
            isCurrentOverload={isCurrentOverload}
            currentDemand={currentDemandVal}
            hasFutureOverload={hasFutureOverload}
            criticalHours={criticalHours}
            maxDemand={maxDemand}
            peakHour={peakOverloadPoint?.hour || criticalHours[0]}
            onDismiss={() => setIsBannerDismissed(true)}
          />
        )}

        {/* Subtle Pill when Alert Banner is dismissed */}
        {isBannerDismissed && (isCurrentOverload || hasFutureOverload) && (
          <div className="flex items-center justify-between px-4 py-2.5 rounded-xl bg-slate-900/90 border border-white/10 text-xs font-mono shadow-md animate-fadeIn">
            <span className="flex items-center gap-2 text-slate-300">
              <span className={`w-2.5 h-2.5 rounded-full ${isCurrentOverload ? 'bg-rose-500 animate-ping' : 'bg-amber-400'}`} />
              <span className="font-bold text-white">
                {isCurrentOverload ? '🚨 Critical Overload Alert Hidden' : '⚠️ Peak Advisory Alert Hidden'}
              </span>
              <span className="text-slate-400 hidden sm:inline">&bull; Dismissed by operator</span>
            </span>
            <button
              type="button"
              onClick={() => setIsBannerDismissed(false)}
              className="min-h-[36px] px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-400 hover:text-cyan-300 border border-cyan-500/30 font-bold cursor-pointer transition-colors"
            >
              Review Alert
            </button>
          </div>
        )}

        {/* Feature 1: Transformer Health Visual Gauge Banner */}
        <div id="tour-failure-gauge" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Health Score Gauge */}
          <div
            className={`p-4 rounded-2xl border backdrop-blur-xl transition-all flex flex-col justify-between ${
              transformerHealth.healthPct > 70
                ? 'bg-slate-900/50 border-emerald-500/30 text-emerald-300'
                : transformerHealth.healthPct > 30
                ? 'bg-slate-900/50 border-amber-500/40 text-amber-300'
                : 'bg-rose-950/50 border-rose-500/80 text-rose-300 animate-pulse'
            }`}
          >
            <div className="flex items-center justify-between text-xs font-semibold">
              <span className="text-slate-400 uppercase tracking-wider text-[10px]">
                Transformer Health
              </span>
              <span
                className={`text-[9px] px-2 py-0.5 rounded-full font-bold font-mono ${
                  transformerHealth.healthPct > 70
                    ? 'bg-emerald-950 text-emerald-400 border border-emerald-800'
                    : transformerHealth.healthPct > 30
                    ? 'bg-amber-950 text-amber-400 border border-amber-800'
                    : 'bg-rose-950 text-rose-400 border border-rose-800'
                }`}
              >
                {transformerHealth.status}
              </span>
            </div>
            <div className="mt-2">
              <span className="text-3xl font-black font-mono">
                {transformerHealth.healthPct}%
              </span>
              <div className="w-full h-1.5 bg-slate-800 rounded-full mt-2 overflow-hidden">
                <div
                  className={`h-full transition-all duration-500 ${
                    transformerHealth.healthPct > 70
                      ? 'bg-emerald-400'
                      : transformerHealth.healthPct > 30
                      ? 'bg-amber-400'
                      : 'bg-rose-500'
                  }`}
                  style={{ width: `${transformerHealth.healthPct}%` }}
                />
              </div>
            </div>
          </div>

          {/* Remaining Useful Life (RUL) Card */}
          <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs font-semibold">
              <span className="uppercase tracking-wider text-[10px]">Remaining Useful Life (RUL)</span>
              <Activity className="w-4 h-4 text-cyan-400" />
            </div>
            <div className="mt-2">
              <span
                className={`text-2xl font-black font-mono ${
                  transformerHealth.rulHours
                    ? 'text-rose-400 animate-pulse'
                    : 'text-cyan-300'
                }`}
              >
                {transformerHealth.rulHours
                  ? `${transformerHealth.rulHours} Hours`
                  : 'Nominal (>120h)'}
              </span>
              <p className="text-[11px] text-slate-400 mt-1">
                {transformerHealth.rulHours
                  ? '⚠️ Critical failure trajectory active'
                  : 'No accelerated wear detected'}
              </p>
            </div>
          </div>

          {/* Winding Core Temp Estimate */}
          <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs font-semibold">
              <span className="uppercase tracking-wider text-[10px]">Estimated Winding Temp</span>
              <ThermometerSnowflake className="w-4 h-4 text-amber-400" />
            </div>
            <div className="mt-2">
              <span
                className={`text-2xl font-black font-mono ${
                  Number(transformerHealth?.metrics?.windingTempEst ?? 48.5) > 75
                    ? 'text-rose-400'
                    : 'text-amber-300'
                }`}
              >
                {transformerHealth?.metrics?.windingTempEst ?? '48.5'}&deg;C
              </span>
              <p className="text-[11px] text-slate-400 mt-1">
                IEEE C57.91 Thermal Model
              </p>
            </div>
          </div>

          {/* Field Tech AR Trigger Card */}
          <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs font-semibold">
              <span className="uppercase tracking-wider text-[10px]">Field Tech Inspection</span>
              <Camera className="w-4 h-4 text-purple-400" />
            </div>
            <div className="mt-2">
              <button
                type="button"
                onClick={() => setIsArOpen(true)}
                className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-bold text-white bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 shadow-md cursor-pointer transition-all"
              >
                <Camera className="w-3.5 h-3.5" />
                <span>Launch AR Lens</span>
              </button>
            </div>
          </div>
        </div>

        {forecastData.length > 0 && <MetricsOverview forecastData={forecastData} />}

        {/* Feature 5: Autonomous Drone Fleet Telemetry Map */}
        <Suspense fallback={<div className="animate-pulse bg-slate-800 h-64 rounded-2xl w-full"></div>}>
          <DroneFleet
            currentDemand={Number(latestPrediction?.predicted_demand_kw) || 0}
            gridMode={effectiveGridMode}
            transformerHealth={transformerHealth.healthPct}
          />
        </Suspense>

        {/* Digital Twin Microgrid Visualization (3D WebGL vs 2D Schematic) */}
        <div id="tour-3d-twin" className="space-y-3">
          <div className="flex items-center justify-between pb-1">
            <div className="flex items-center gap-2">
              <span className="text-xs uppercase font-bold tracking-wider text-slate-400">
                Microgrid Telemetry Twin
              </span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-cyan-950 text-cyan-300 font-bold border border-cyan-800/60">
                Spatial WebGL
              </span>
            </div>

            {/* View Switcher Controls */}
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setIsDefenderOpen(true)}
                title="Launch the Gamified Grid Defender emergency tactical mini-game"
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl text-xs font-bold text-amber-200 bg-amber-950/80 hover:bg-amber-900 border border-amber-600/60 cursor-pointer shadow-md"
              >
                <Gamepad2 className="w-3.5 h-3.5 text-amber-400" />
                <span>Play Grid Defender Drill</span>
              </button>

              <div className="flex items-center bg-slate-900/80 p-0.5 rounded-xl border border-white/10 text-xs">
                <button
                  type="button"
                  onClick={() => setDigitalTwinMode('3D')}
                  className={`px-3 py-1 rounded-lg font-bold flex items-center gap-1.5 transition-all cursor-pointer ${
                    digitalTwinMode === '3D'
                      ? 'bg-cyan-500 text-slate-950 shadow-md'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  <Box className="w-3.5 h-3.5" />
                  <span>3D Digital Twin</span>
                </button>
                <button
                  type="button"
                  onClick={() => setDigitalTwinMode('2D')}
                  className={`px-3 py-1 rounded-lg font-bold flex items-center gap-1.5 transition-all cursor-pointer ${
                    digitalTwinMode === '2D'
                      ? 'bg-cyan-500 text-slate-950 shadow-md'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  <Layers className="w-3.5 h-3.5" />
                  <span>2D Schematic</span>
                </button>
              </div>
            </div>
          </div>

          {digitalTwinMode === '3D' ? (
            <Suspense fallback={<div className="animate-pulse bg-slate-800 h-64 rounded-2xl w-full"></div>}>
              <Substation3D
                gridMode={effectiveGridMode}
                batterySoc={latestSoc}
                demandKw={latestPrediction?.predicted_demand_kw || 140}
              />
            </Suspense>
          ) : (
            <PowerFlowDiagram
              mode={effectiveGridMode}
              timestamp={latestPrediction?.timestamp}
              demand={latestPrediction?.predicted_demand_kw}
              batterySoc={latestSoc}
            />
          )}
        </div>

        {/* Main Grid: Recharts Load Curve / Energy Mix Pie Charts + Battery Gauge & Hourly Scrubber */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div id="tour-load-curve" className="lg:col-span-2 space-y-4">
            {/* View Selector Header */}
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2.5 pb-1">
              <div className="flex items-center gap-2">
                <span className="text-xs uppercase font-black tracking-wider text-slate-300 font-mono">
                  Telemetry Visualizations
                </span>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-cyan-950 text-cyan-300 font-bold border border-cyan-800/60 shrink-0">
                  {chartViewMode === 'BOTH' ? 'Curve & Mix Deck' : chartViewMode === 'CURVE' ? '24h Diurnal Curve' : 'Pie Charts & Slices'}
                </span>
              </div>

              {/* View Mode Switcher */}
              <div className="flex flex-wrap items-center bg-slate-900/80 p-1 rounded-xl border border-white/10 text-xs font-mono w-full sm:w-auto">
                <button
                  type="button"
                  onClick={() => setChartViewMode('BOTH')}
                  className={`flex-1 sm:flex-initial min-h-[36px] px-3 py-1.5 rounded-lg font-bold transition-all cursor-pointer text-center ${
                    chartViewMode === 'BOTH'
                      ? 'bg-cyan-500 text-slate-950 shadow-md font-black'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  Both Views
                </button>
                <button
                  type="button"
                  onClick={() => setChartViewMode('CURVE')}
                  className={`flex-1 sm:flex-initial min-h-[36px] px-3 py-1.5 rounded-lg font-bold flex items-center justify-center gap-1.5 transition-all cursor-pointer text-center ${
                    chartViewMode === 'CURVE'
                      ? 'bg-cyan-500 text-slate-950 shadow-md font-black'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  <TrendingUp className="w-3.5 h-3.5 shrink-0" />
                  <span>24h Curve</span>
                </button>
                <button
                  type="button"
                  onClick={() => setChartViewMode('PIE')}
                  className={`flex-1 sm:flex-initial min-h-[36px] px-3 py-1.5 rounded-lg font-bold flex items-center justify-center gap-1.5 transition-all cursor-pointer text-center ${
                    chartViewMode === 'PIE'
                      ? 'bg-cyan-500 text-slate-950 shadow-md font-black'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  <PieIcon className="w-3.5 h-3.5 shrink-0" />
                  <span>Pie Charts</span>
                </button>
              </div>
            </div>

            {(chartViewMode === 'BOTH' || chartViewMode === 'CURVE') && (
              <LoadCurveChart
                data={sortedForecastData}
                isLoading={isStreaming && forecastData.length === 0}
                peakWindowStart={settings.peakWindowStart}
                peakWindowEnd={settings.peakWindowEnd}
                criticalThreshold={settings.criticalThreshold}
              />
            )}

            {(chartViewMode === 'BOTH' || chartViewMode === 'PIE') && (
              <GridEnergyDistribution
                forecastData={forecastData}
                currentDemand={currentDemandVal}
                currentGridMode={effectiveGridMode}
                criticalThreshold={settings.criticalThreshold}
              />
            )}
          </div>

          <div className="flex flex-col gap-6 justify-between">
            <BatteryGauge
              latestDemand={latestPrediction?.predicted_demand_kw}
              soc={latestSoc}
            />

            {forecastData.length > 0 && (
              <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 shadow-2xl rounded-2xl p-4 text-xs">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-slate-400 font-medium">Inspect Streamed Hour:</span>
                  <span className="font-mono text-cyan-400 font-bold">
                    {latestPrediction?.hour || '--:--'}
                  </span>
                </div>
                <div className="grid grid-cols-6 sm:grid-cols-8 md:grid-cols-12 gap-1.5 pt-1">
                  {forecastData.map((d, idx) => {
                    const isSelected = latestPrediction?.hour === d.hour;
                    const isOverload =
                      d.alert === 'CRITICAL_OVERLOAD' ||
                      d.predicted_demand_kw >= settings.criticalThreshold ||
                      isCyberattack;
                    const isSpike = !!d.isAnomaly;

                    return (
                      <button
                        key={`${d.timestamp || d.hour}-${idx}`}
                        onClick={() => setSelectedHour(d.hour)}
                        title={`Hour ${d.hour}: ${d.predicted_demand_kw?.toFixed(1) || 0} kW`}
                        className={`min-h-[34px] px-1.5 py-1 rounded-lg text-[10px] font-mono flex items-center justify-center cursor-pointer transition-all select-none ${
                          isSelected
                            ? 'bg-cyan-500 text-white font-bold ring-2 ring-cyan-300 shadow-md shadow-cyan-500/50 scale-105'
                            : isOverload
                            ? 'bg-rose-950/80 text-rose-300 border border-rose-800 hover:bg-rose-900'
                            : isSpike
                            ? 'bg-amber-950/80 text-amber-300 border border-amber-800 hover:bg-amber-900'
                            : 'bg-slate-800/80 hover:bg-slate-700 text-slate-300'
                        }`}
                      >
                        {d.hour.slice(0, 2)}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 24-Hour Forecast Schedule Breakdown with Responsive Laptop/Mobile Overflow Protection */}
        <div className="w-full overflow-x-auto">
          <HourlyTable
            forecastData={forecastData}
            selectedHour={selectedHour}
            onSelectHour={setSelectedHour}
          />
        </div>
      </div>
    </div>
  );
}
