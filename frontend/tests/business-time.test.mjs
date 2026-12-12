import {test} from 'node:test';
import assert from 'node:assert/strict';
import {clubDayKey,clubInput,clubFromInput,initializeClubTime} from '../src/shared/lib/clubTime.ts';

test('BL-011: club midnight/year and inputs ignore browser timezone',()=>{
  const old=process.env.TZ;
  try {
    process.env.TZ='America/New_York';
    assert.equal(clubDayKey('2026-12-31T21:30:00Z'),'2027-01-01');
    assert.equal(clubInput('2026-12-31T21:30:00Z'),'2027-01-01T00:30');
    assert.equal(clubFromInput('2027-01-01T00:30').toISOString(),'2026-12-31T21:30:00.000Z');
  } finally {if(old===undefined)delete process.env.TZ;else process.env.TZ=old;}
});

test('BL-011: backend timezone configuration and DST gaps/ambiguity',async()=>{
  const original=globalThis.fetch;
  try {
    globalThis.fetch=async()=>({ok:true,json:async()=>({club_timezone:'Europe/Berlin'})});
    await initializeClubTime();
    assert.equal(clubFromInput('2027-01-01T10:00').toISOString(),'2027-01-01T09:00:00.000Z');
    assert.throws(()=>clubFromInput('2027-03-28T02:30'),/Такого времени нет/);
    assert.throws(()=>clubFromInput('2027-10-31T02:30'),/Неоднозначное время/);
  } finally {
    globalThis.fetch=async()=>({ok:true,json:async()=>({club_timezone:'Europe/Moscow'})});
    await initializeClubTime();globalThis.fetch=original;
  }
});
