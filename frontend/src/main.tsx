import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { Alert, CssBaseline, ThemeProvider } from '@mui/material'
import { AuthProvider } from './features/authorization/model/AuthProvider';
import { theme } from './app/styles/theme';
import { initializeClubTime } from './shared/lib/clubTime';

let configurationError='';
try {await initializeClubTime();} catch {
  configurationError='Не удалось загрузить настройки клуба. Проверьте соединение и обновите страницу перед работой с расписанием.';
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      {configurationError&&<Alert severity="error">{configurationError}</Alert>}
      <AuthProvider>
        <App />
      </AuthProvider>
    </ThemeProvider>
  </StrictMode>,
)
