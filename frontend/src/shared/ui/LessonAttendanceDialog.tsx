import {useEffect,useState} from 'react';
import {Alert,Button,Dialog,DialogTitle,DialogContent,DialogActions,Stack,Typography,TextField} from '@mui/material';
import {businessRequest} from '../api/business';
import type {LessonDetail,Participant} from '../api/staff';
import {ActionMenu} from './ActionMenu';
import {useNow} from '../lib/useNow';
import {clubFormat} from '../lib/clubTime';

const labels:Record<string,string>={reserved:'Ожидает отметки посещения',attended:'Посетил',no_show:'Не явился',cancelled:'Отменено',open:'Открыто',completed:'Завершено',draft:'Черновик'};
export function LessonAttendanceDialog({id,close,admin=false}:{id:number;close:()=>void;admin?:boolean}) {
  const [data,setData]=useState<LessonDetail|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [version,setVersion]=useState(0),[correction,setCorrection]=useState<{participant:Participant;status:string}|null>(null),[reason,setReason]=useState('');
  const now=useNow(),path=admin?`/admin/sessions/${id}`:`/staff/me/lessons/${id}`;
  useEffect(()=>{let cancelled=false;businessRequest<LessonDetail>(path+(admin?'/participants':''))
    .then(value=>{if(!cancelled)setData(value);}).catch(e=>{if(!cancelled)setError(String(e.message));});
    return()=>{cancelled=true;};},[path,admin,version]);
  async function mutate(suffix:string,method:string,value?:unknown) {
    setBusy(true);setError('');
    try {await businessRequest(path+suffix,method,value);setVersion(v=>v+1);setCorrection(null);setReason('');}
    catch(e){setError(e instanceof Error?e.message:'Не удалось сохранить');}finally{setBusy(false);}
  }
  function mark(participant:Participant,status:string) {
    if(participant.status==='reserved')void mutate(`/bookings/${participant.booking_id}/attendance`,'PATCH',{status});
    else {setReason('');setCorrection({participant,status});}
  }
  const canMark=data&&new Date(data.lesson.starts_at).getTime()<=now&&
    (data.lesson.status==='open'||(admin&&data.lesson.status==='completed'));
  const canComplete=data?.lesson.status==='open'&&new Date(data.lesson.ends_at).getTime()<=now&&data.participants.every(p=>p.status!=='reserved');
  return <>
    <Dialog open onClose={busy?undefined:close} fullWidth maxWidth="md">
      <DialogTitle>Занятие {data?.lesson.service_name}</DialogTitle>
      <DialogContent>
        {error&&<Alert severity="error">{error}</Alert>}
        {data&&<>
          <Typography>{clubFormat(data.lesson.starts_at)} · {data.lesson.room_name} · {labels[data.lesson.status]}</Typography>
          <Typography variant="h6" sx={{my:2}}>Участники</Typography>
          {!data.participants.length&&<Typography>Записей нет</Typography>}
          <Stack sx={{gap:2}}>{data.participants.map(p=><Stack key={p.booking_id} direction="row" sx={{gap:1,alignItems:'center',flexWrap:'wrap'}}>
            <Typography sx={{flex:1,minWidth:0,overflowWrap:'anywhere'}}>{p.full_name} · {labels[p.status]}</Typography>
            {canMark&&p.status!=='cancelled'&&<ActionMenu label={p.full_name} disabled={busy} items={[
              {label:'Посетил',icon:'check',disabled:p.status==='attended',onSelect:()=>mark(p,'attended')},
              {label:'Не явился',icon:'cancel',danger:true,disabled:p.status==='no_show',onSelect:()=>mark(p,'no_show')},
            ]}/>}
          </Stack>)}</Stack>
          <Alert severity="info" sx={{mt:2}}>Исправление отметки требует причины. После завершения исправляет только администратор. Завершение доступно после окончания и отметки всех участников.</Alert>
        </>}
      </DialogContent>
      <DialogActions><Button disabled={busy||!canComplete} onClick={()=>void mutate('/complete','POST')}>Завершить занятие</Button><Button disabled={busy} onClick={close}>Закрыть</Button></DialogActions>
    </Dialog>
    <Dialog open={!!correction} onClose={busy?undefined:()=>setCorrection(null)} fullWidth maxWidth="sm">
      <DialogTitle>Исправить отметку посещаемости</DialogTitle>
      <DialogContent><Typography>{correction?.participant.full_name}: {labels[correction?.status??'']}</Typography>
        <TextField autoFocus fullWidth multiline label="Причина исправления" value={reason} onChange={e=>setReason(e.target.value)} sx={{mt:2}}/>
        {error&&<Alert severity="error">{error}</Alert>}
      </DialogContent>
      <DialogActions><Button disabled={busy} onClick={()=>setCorrection(null)}>Отмена</Button><Button disabled={busy||!reason.trim()} onClick={()=>correction&&void mutate(`/bookings/${correction.participant.booking_id}/attendance`,'PATCH',{status:correction.status,reason})}>Сохранить исправление</Button></DialogActions>
    </Dialog>
  </>;
}
