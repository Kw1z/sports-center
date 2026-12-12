import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {randomBytes} from 'node:crypto';

type Credentials={email:string;password:string};
type Fixture={accounts:Record<string,Credentials>;ui_correction:number;ui_nostaff:number};
function fixture():Fixture {
  if(process.env.BLUEPULSE_ISOLATED_TESTS!=='1'||!process.env.BLUEPULSE_STAFF_FIXTURE)throw new Error('Requires isolated business fixtures');
  return JSON.parse(readFileSync(process.env.BLUEPULSE_STAFF_FIXTURE,'utf8'));
}
async function login(page:Page,credentials:Credentials,role:string) {
  await page.goto('/login');await page.locator('[name=email]').fill(credentials.email);
  await page.locator('[name=password]').fill(credentials.password);await page.locator('[type=submit]').click();
  await page.waitForURL(role==='admin'?'**/admin':role==='staff'?'**/staff/schedule':'**/');
  return {Authorization:`Bearer ${await page.evaluate(()=>sessionStorage.getItem('bluepulse_token'))}`};
}
const row=(page:Page,id:number)=>page.locator(`[data-session-id="${id}"]`);
async function action(page:Page,id:number,name:string) {
  await row(page,id).getByRole('button',{name:/^Действия:/}).click();
  await page.getByRole('menuitem',{name,exact:true}).click();
}

test('business: drafts, arbitrary date booking, replacement ownership and atomic client block',async({page,browser})=>{
  test.setTimeout(150000);
  const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
  const headers=await login(page,fixture().accounts.admin,'admin');
  const tag=randomBytes(5).toString('hex');
  async function create(path:string,data:unknown) {
    const r=await page.request.post('/api'+path,{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json();
  }
  const service=await create('/admin/services',{code:`ui_${tag}`,name:`UI business ${tag}`,booking_type:'group',duration_minutes:60,requires_staff:true,price:150,currency_code:'RUB'});
  const roomA=await create('/admin/rooms',{name:`UI room A ${tag}`,max_capacity:4});
  const roomB=await create('/admin/rooms',{name:`UI room B ${tag}`,max_capacity:4});
  const trainers=[];
  for(const name of ['A','B']) {
    const staff=await create('/admin/staff',{display_name:`UI trainer ${name} ${tag}`,position:'Trainer'});
    const account={email:`trainer.${name.toLowerCase()}.${tag}@example.com`,password:randomBytes(18).toString('hex')};
    await create(`/admin/staff/${staff.id}/account`,account);
    await create(`/admin/staff/${staff.id}/services`,{service_id:service.id});
    const response=await page.request.post('/api/auth/login',{data:account});expect(response.status()).toBe(200);
    trainers.push({...staff,token:(await response.json()).access_token});
  }
  const target=new Date(Date.now()+120*86400000).toISOString().slice(0,10);
  const startsAt=`${target}T11:00:00+03:00`,endsAt=`${target}T12:00:00+03:00`;
  // First draft is saved through the real creation form.
  await page.goto('/admin/sessions/new');
  await page.getByLabel('Услуга',{exact:true}).click();await page.getByRole('option',{name:new RegExp(`^${service.name}`)}).click();
  await page.getByLabel('Дата',{exact:true}).fill(target);await page.getByLabel('Начало',{exact:true}).fill('11:00');
  await page.getByLabel('Помещение',{exact:true}).click();await page.getByRole('option',{name:new RegExp(`^${roomA.name}`)}).click();
  await page.getByLabel('Сотрудник (необязательно)',{exact:true}).click();await page.getByRole('option',{name:trainers[0].display_name,exact:true}).click();
  await page.getByLabel('Количество мест',{exact:true}).fill('4');
  const saved=page.waitForResponse(r=>r.url().endsWith('/api/admin/sessions')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Сохранить черновик',exact:true}).click();
  const savedResponse=await saved;expect(savedResponse.status()).toBe(201);const first=await savedResponse.json();
  await page.waitForURL('**/admin/sessions');
  const second=await create('/admin/sessions',{service_id:service.id,room_id:roomA.id,staff_id:trainers[0].id,capacity:4,status:'draft',starts_at:startsAt,ends_at:endsAt});
  await page.reload();await action(page,first.id,'Опубликовать');
  await expect(row(page,first.id)).toContainText('Опубликовано');
  await action(page,first.id,'Снять с публикации');
  await expect(row(page,first.id)).toContainText('Черновик');
  await action(page,first.id,'Опубликовать');
  await expect(row(page,first.id)).toContainText('Опубликовано');
  const conflict=page.waitForResponse(r=>r.url().endsWith(`/api/admin/sessions/${second.id}/status`)&&r.status()===409);
  await action(page,second.id,'Опубликовать');await conflict;
  await expect(row(page,second.id)).toContainText('Черновик');
  await action(page,second.id,'Удалить черновик');
  await page.getByRole('dialog').getByRole('button',{name:'Удалить',exact:true}).click();
  await expect(row(page,second.id)).toHaveCount(0);

  const credentials={email:`client.${tag}@example.com`,password:randomBytes(18).toString('hex')};
  const registration=await page.request.post('/api/auth/register',{data:{...credentials,full_name:`UI client ${tag}`}});
  expect(registration.status()).toBe(201);const client=await registration.json();
  const context=await browser.newContext({baseURL:process.env.BLUEPULSE_E2E_URL,locale:'ru-RU',timezoneId:'America/New_York'});
  const visitor=await context.newPage();visitor.on('pageerror',e=>errors.push(e.message));
  const clientHeaders=await login(visitor,credentials,'client');
  await visitor.goto('/schedule');
  const periodResponse=visitor.waitForResponse(r=>r.url().includes('/api/sessions?')&&r.status()===200);
  await visitor.getByLabel('Дата занятия (время клуба)').fill(target);
  const period=new URL((await periodResponse).url());
  expect(new Date(period.searchParams.get('starts_before')!).getTime()-new Date(period.searchParams.get('starts_from')!).getTime()).toBe(7*86400000);
  await expect(visitor.getByRole('heading',{name:service.name,exact:true})).toBeVisible();
  await expect(row(visitor,first.id).getByText('11:00',{exact:true})).toBeVisible();
  await row(visitor,first.id).getByRole('button',{name:'Записаться',exact:true}).click();
  await expect(row(visitor,first.id).getByRole('button',{name:'Вы записаны',exact:true})).toBeDisabled();
  const oldBooking=(await(await visitor.request.get('/api/bookings/my',{headers:clientHeaders})).json()).find((b:{session_id:number})=>b.session_id===first.id);

  await page.reload();await row(page,first.id).getByRole('button',{name:/^Действия:/}).click();
  await expect(page.getByRole('menuitem',{name:'Снять с публикации (есть история бронирований)',exact:true})).toBeDisabled();
  await page.getByRole('menuitem',{name:'Изменить',exact:true}).click();
  const dialog=page.getByRole('dialog');await expect(dialog.getByLabel('Начало',{exact:true})).toBeDisabled();
  await dialog.getByLabel('Зал',{exact:true}).click();await page.getByRole('option',{name:new RegExp(`^${roomB.name}`)}).click();
  await dialog.getByLabel('Тренер',{exact:true}).click();await page.getByRole('option',{name:trainers[1].display_name,exact:true}).click();
  await dialog.getByRole('button',{name:'Сохранить',exact:true}).click();await expect(dialog).not.toBeVisible();
  expect((await page.request.get(`/api/staff/me/lessons/${first.id}`,{headers:{Authorization:`Bearer ${trainers[0].token}`}})).status()).toBe(404);
  expect((await page.request.get(`/api/staff/me/lessons/${first.id}`,{headers:{Authorization:`Bearer ${trainers[1].token}`}})).status()).toBe(200);
  await visitor.goto('/bookings');await expect(visitor.getByText(roomB.name,{exact:true})).toBeVisible();
  await expect(visitor.getByText(trainers[1].display_name,{exact:true})).toBeVisible();
  await expect(visitor.getByText(/Зал или тренер заменены/)).toBeVisible();

  await page.goto('/admin/users');
  await page.getByText(credentials.email,{exact:true}).locator('..').getByRole('button',{name:'Профиль',exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'Заблокировать',exact:true}).click();
  const warning=page.getByRole('dialog').filter({has:page.getByRole('heading',{name:'Подтвердить блокировку',exact:true})});
  await expect(warning).toContainText('автоматически отменено: 1');
  await warning.getByRole('button',{name:'Подтвердить блокировку',exact:true}).click();
  await expect(warning).not.toBeVisible();
  expect((await visitor.request.get('/api/auth/me',{headers:clientHeaders})).status()).toBe(401);
  await page.getByRole('dialog').getByRole('button',{name:'Разблокировать',exact:true}).click();
  await expect(page.getByRole('dialog').getByRole('button',{name:'Заблокировать',exact:true})).toBeVisible();
  expect((await visitor.request.get('/api/auth/me',{headers:clientHeaders})).status()).toBe(401);
  const newHeaders=await login(visitor,credentials,'client');
  const bookings=await(await visitor.request.get('/api/bookings/my',{headers:newHeaders})).json();
  expect(bookings.find((b:{id:number})=>b.id===oldBooking.id).status).toBe('cancelled');
  expect((await(await page.request.get(`/api/sessions/${first.id}`)).json()).booked_count).toBe(0);
  const rebook=await visitor.request.post('/api/bookings',{headers:newHeaders,data:{session_id:first.id}});
  expect(rebook.status()).toBe(201);expect((await rebook.json()).id).not.toBe(oldBooking.id);
  expect(client.id).toBeGreaterThan(0);expect(errors).toEqual([]);await context.close();
});

test('business: staff correction, admin correction after completion and no-staff completion',async({page})=>{
  test.setTimeout(90000);const f=fixture();
  await login(page,f.accounts.staff,'staff');
  await page.goto(`/staff/schedule?lesson=${f.ui_correction}`);
  let dialog=page.getByRole('dialog');await dialog.getByRole('button',{name:/^Действия:/}).click();
  await page.getByRole('menuitem',{name:'Не явился',exact:true}).click();
  await expect(dialog.getByText(/client fixture · Не явился/)).toBeVisible();
  await dialog.getByRole('button',{name:/^Действия:/}).click();await page.getByRole('menuitem',{name:'Посетил',exact:true}).click();
  let reason=page.getByRole('dialog').filter({has:page.getByRole('heading',{name:'Исправить отметку посещаемости'})});
  await expect(reason.getByRole('button',{name:'Сохранить исправление'})).toBeDisabled();
  await reason.getByLabel('Причина исправления').fill('Посетитель найден в списке');
  await reason.getByRole('button',{name:'Сохранить исправление'}).click();await expect(reason).not.toBeVisible();
  await dialog.getByRole('button',{name:'Завершить занятие'}).click();await expect(dialog.getByText(/Завершено/)).toBeVisible();
  await expect(dialog.getByRole('button',{name:/^Действия:/})).toHaveCount(0);
  await login(page,f.accounts.admin,'admin');await page.goto('/admin/sessions');
  await action(page,f.ui_correction,'Участники и посещаемость');dialog=page.getByRole('dialog');
  await dialog.getByRole('button',{name:/^Действия:/}).click();await page.getByRole('menuitem',{name:'Не явился',exact:true}).click();
  reason=page.getByRole('dialog').filter({has:page.getByRole('heading',{name:'Исправить отметку посещаемости'})});
  await reason.getByLabel('Причина исправления').fill('Исправлено по журналу посещений');
  await reason.getByRole('button',{name:'Сохранить исправление'}).click();await expect(reason).not.toBeVisible();
  await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();
  await action(page,f.ui_nostaff,'Участники и посещаемость');dialog=page.getByRole('dialog');
  await expect(dialog.getByRole('button',{name:'Завершить занятие'})).toBeDisabled();
  await dialog.getByRole('button',{name:/^Действия:/}).click();await page.getByRole('menuitem',{name:'Посетил',exact:true}).click();
  await dialog.getByRole('button',{name:'Завершить занятие'}).click();await expect(dialog.getByText(/Завершено/)).toBeVisible();
  await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();
  const headers=await login(page,f.accounts.client,'client');
  const bookings=await(await page.request.get('/api/bookings/my',{headers})).json();
  expect(bookings.find((b:{session_id:number})=>b.session_id===f.ui_correction).status).toBe('no_show');
  expect(bookings.find((b:{session_id:number})=>b.session_id===f.ui_nostaff).status).toBe('attended');
  await page.goto('/bookings');await page.getByRole('button',{name:'История',exact:true}).click();
  const active=bookings.filter((b:{status:string;session:{ends_at:string}})=>b.status==='reserved'&&new Date(b.session.ends_at).getTime()>Date.now()).length;
  await expect(page.getByText('Активных',{exact:true}).locator('..').getByText(String(active),{exact:true})).toBeVisible();
  await expect(page.getByText('Посещено',{exact:true}).first()).toBeVisible();
  await expect(page.getByText('Не явился',{exact:true}).first()).toBeVisible();
});

test('business: staff current week follows club midnight while custom dates stay selected',async({page})=>{
  await page.clock.install({time:new Date('2027-01-03T20:59:30Z')});
  await login(page,fixture().accounts.staff,'staff');
  const from=page.getByLabel('С даты',{exact:true});
  await expect(from).toHaveValue('2026-12-28');
  await page.clock.fastForward(90000);await expect(from).toHaveValue('2027-01-04');
  await page.locator('summary').click();
  await page.getByLabel('До даты (не включительно)').fill('2027-06-21');await from.fill('2027-06-14');
  await page.clock.fastForward(86400000);await expect(from).toHaveValue('2027-06-14');
});

test('business: current club week rolls across midnight/year and preserves chosen future date',async({page})=>{
  await page.clock.install({time:new Date('2027-01-03T20:59:30Z')});await page.goto('/schedule');
  const days=page.getByRole('button',{name:/^(пн|вт|ср|чт|пт|сб|вс)\s*\d/i});await expect(days).toHaveCount(7);
  await expect(days.first()).toContainText('28');
  const response=page.waitForResponse(r=>r.url().includes('/api/sessions?')&&new URL(r.url()).searchParams.get('starts_from')==='2027-01-03T21:00:00.000Z');
  await page.clock.fastForward(90000);await response;await expect(days.first()).toContainText('4');
  await expect(days.first()).toBeEnabled();
  await page.getByLabel('Дата занятия (время клуба)').fill('2027-06-14');
  await expect(days.first()).toContainText('14');await page.clock.fastForward(86400000);
  await expect(page.getByLabel('Дата занятия (время клуба)')).toHaveValue('2027-06-14');
  await page.getByRole('button',{name:'Сегодня',exact:true}).click();
  await expect(page.getByLabel('Дата занятия (время клуба)')).toHaveValue('2027-01-05');
});
