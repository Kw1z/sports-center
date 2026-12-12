/** Business calendar values are wall times in the club, never the browser zone. */
let zone = "Europe/Moscow";
export const clubTimeZone = () => zone;
export async function initializeClubTime() {
  const response = await fetch('/api/config');
  if (!response.ok) throw new Error('Не удалось получить часовой пояс клуба');
  const config = await response.json();
  new Intl.DateTimeFormat('ru-RU', { timeZone: config.club_timezone }).format();
  zone = config.club_timezone;
}
const parts = (value: string | number | Date) => Object.fromEntries(
  new Intl.DateTimeFormat('en-GB', { timeZone: zone, year:'numeric', month:'2-digit', day:'2-digit',
    hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23' }).formatToParts(new Date(value))
    .filter(p=>p.type!=='literal').map(p=>[p.type,p.value]));
export const clubDayKey = (value: string | number | Date = Date.now()) => {
  const p=parts(value); return `${p.year}-${p.month}-${p.day}`;
};
export const clubInput = (value: string | number | Date) => {
  const p=parts(value); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
};
export const clubFormat = (value: string | number | Date, options: Intl.DateTimeFormatOptions = {}) =>
  new Date(value).toLocaleString('ru-RU', {timeZone:zone, ...options});
/** A calendar-only Date; don't send its toISOString() to the server. */
export const clubWallDate = (value: string | number | Date = Date.now()) => new Date(clubInput(value));
export function clubFromInput(value: string) {
  const target=Date.parse(value+'Z');
  if(!Number.isFinite(target)) throw new Error('Проверьте дату и время клуба');
  let instant=target;
  for(let i=0;i<5;i++) {
    const p=parts(instant);
    const wall=Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}Z`);
    const delta=target-wall;
    if(delta===0) break;
    instant+=delta;
  }
  if(clubInput(instant)!==value.slice(0,16)) throw new Error('Такого времени нет в часовом поясе клуба');
  for(const delta of [-3600000,3600000]) {
    if(clubInput(instant+delta)===value.slice(0,16)) throw new Error('Неоднозначное время перехода часового пояса');
  }
  return new Date(instant);
}
