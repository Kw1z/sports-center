import { apiRequest } from './auth';
export function businessRequest<T>(path: string, method='GET', value?: unknown) {
  return apiRequest<T>(path, {method,
    headers:{Authorization:`Bearer ${sessionStorage.getItem('bluepulse_token')}`},
    ...(value===undefined?{}:{body:JSON.stringify(value)})});
}
