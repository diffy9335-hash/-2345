import os, asyncio, logging
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
import sync_client
async def api(route,u,**kw):return await asyncio.to_thread(sync_client.call,route,dict(uid=u.effective_user.id,**kw))
def menu(rows):return K([[B(t,callback_data=d)] for t,d in rows])
async def start(u,c):
 c.user_data.clear();r=await api('coach_list',u);rows=[]
 for f in r['fixtures']:rows.append((f"{f['home']} — {f['away']} · {f['day']}",f"f:{f['id']}:{f['club_id']}"))
 text='MNFL · Тренерский штаб\nВыберите ближайший матч.' if rows else 'Нет доступных матчей. Владелец клуба должен назначить вас тренером.'
 text+='\nВладелец: /coach ID_клуба Telegram_ID (0 — снять тренера).\nВаши клубы: '+(', '.join(f"{x['name']} #{x['id']}" for x in r['clubs']) or 'нет')
 if u.callback_query:await u.callback_query.edit_message_text(text,reply_markup=menu(rows))
 else:await u.message.reply_text(text,reply_markup=menu(rows))
async def assign(u,c):
 if len(c.args)!=2:raise ValueError('Формат: /coach ID_клуба Telegram_ID')
 await api('coach_assign',u,club_id=int(c.args[0]),coach=int(c.args[1]));await u.message.reply_text('Назначение сохранено.')
async def click(u,c):
 q=u.callback_query;await q.answer();d=q.data
 if d=='menu':return await start(u,c)
 if d.startswith('f:'):
  _,fid,cid=d.split(':');r=await api('coach_roster',u,fixture_id=int(fid),club_id=int(cid));c.user_data.clear();c.user_data['fixture']=r
  text=f"{r['home']} — {r['away']}\n{r['day']} · тур {r['round']} · {r['phase']}\nПриём с 18:00 предыдущего дня до 01:00 МСК\nЗаявка: "+('принята' if r['submitted'] else 'не принята')
  await q.edit_message_text(text,reply_markup=menu(([('Отправить новую заявку','begin')] if not r['closed'] else [])+[('Назад','menu')]))
 elif d=='begin':
  r=c.user_data.get('fixture');
  if not r:raise ValueError('Откройте матч заново: /start')
  r=await api('coach_roster',u,fixture_id=r['id'],club_id=r['club_id']);c.user_data['fixture']=r
  if r['closed']:raise ValueError('Приём с 18:00 предыдущего дня до 01:00 МСК')
  c.user_data['step']='lineup';c.user_data['parts']=[]
  text='Доступные игроки (номер — имя, позиция, рейтинг):\n'+'\n'.join(f"{i}. {p['name']} | {p['pos']} | {p['rating']}" for i,p in enumerate(r['players'],1))+'\n\nОтправьте по шаблону:\nОснова: 1 2 3 4 5 6 7 8 9 10 11\nЗапасные: 12 13\n(номер из списка, не номер футболки).'
  await q.edit_message_text(text,reply_markup=menu([('Отмена','menu')]))
 elif d=='save':
  r=c.user_data.get('fixture');body=c.user_data.get('body');parts=c.user_data.get('parts',[])
  if not r or not body or not parts:raise ValueError('Сначала отправьте состав и тактику')
  await api('coach_submit',u,fixture_id=r['id'],club_id=r['club_id'],fingerprint=r['fingerprint'],body=dict(body,parts=parts));c.user_data.clear();await q.edit_message_text('Заявка принята. До 01:00 МСК можно отправить новую версию.',reply_markup=menu([('В меню','menu')]))
async def message(u,c):
 step=c.user_data.get('step');r=c.user_data.get('fixture');text=u.message.text.strip()
 if not step or not r:return await u.message.reply_text('Выберите матч: /start')
 if step=='lineup':
  lines=text.splitlines()
  if len(lines)!=2 or not lines[0].lower().startswith('основа:') or not lines[1].lower().startswith('запасные:'):raise ValueError('Используйте две строки: Основа: ... и Запасные: ...')
  nums=[list(map(int,l.split(':',1)[1].split())) for l in lines];alln=nums[0]+nums[1]
  if len(nums[0])!=11 or len(nums[1])>9 or len(set(alln))!=len(alln) or any(not 1<=n<=len(r['players']) for n in alln):raise ValueError('11 основных, до 9 запасных, без повторов')
  if sum(r['players'][n-1]['pos']=='GK' for n in nums[0])!=1:raise ValueError('В основе ровно один вратарь')
  c.user_data['body']=dict(zip(('start','bench'),[[r['players'][n-1]['id'] for n in ns] for ns in nums]));c.user_data['step']='tactic';await u.message.reply_text('Отправьте тактику: максимум 3 сообщения. Укажите схему, игру с мячом, без мяча и переходы. После последнего нажмите «Сохранить».');return
 parts=c.user_data['parts']
 if len(parts)>=3:raise ValueError('Лимит 3 сообщения. Нажмите «Сохранить» или начните заново.')
 if not text:raise ValueError('Пустая тактика')
 parts.append(text);await u.message.reply_text(f'Тактика: {len(parts)}/3',reply_markup=menu([('Сохранить','save'),('Отмена','menu')]))
def safe(fn):
 async def wrapped(u,c):
  try:await fn(u,c)
  except (ValueError,KeyError,TypeError) as e:await u.effective_message.reply_text(str(e))
  except Exception:logging.exception('Coach operation');await u.effective_message.reply_text('Ошибка операции. Попробуйте снова.')
 return wrapped
async def reminders(app):
 while True:
  try:
   data=await asyncio.to_thread(sync_client.call,'coach_reminders',{})
   for item in data['items']:
    try:
     await app.bot.send_message(item['uid'],item['body'])
     await asyncio.to_thread(sync_client.call,'coach_reminder_ack',dict(id=item['id'],uid=item['uid']))
    except Exception:logging.warning('Reminder delivery failed for %s',item['uid'])
  except Exception:logging.exception('Reminder polling failed')
  await asyncio.sleep(60)
async def launch(app):app.bot_data['reminders']=asyncio.create_task(reminders(app))
async def stop(app):
 task=app.bot_data.get('reminders')
 if task:task.cancel();await asyncio.gather(task,return_exceptions=True)
if __name__=='__main__':
 logging.basicConfig(level=logging.INFO);logging.getLogger('httpx').setLevel(logging.WARNING)
 app=Application.builder().token(os.environ['COACH_BOT_TOKEN']).post_init(launch).post_stop(stop).build();app.add_handler(CommandHandler('start',safe(start),filters=filters.ChatType.PRIVATE));app.add_handler(CommandHandler('coach',safe(assign),filters=filters.ChatType.PRIVATE));app.add_handler(CallbackQueryHandler(safe(click)));app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,safe(message)));app.run_polling()
