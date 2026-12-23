import { useState } from 'react'
import { ChevronRight, Clapperboard, LightbulbOff, TriangleAlert, X } from 'lucide-react'
import { isActive, nameIn } from '../hooks/deviceControls'
import ActionConfirm from './ActionConfirm'
import Activity from './Activity'
import DeviceRow from './DeviceRow'
import House from './House'
import styles from './HomeView.module.css'

const ROOM_KEY = 'home_room' // the room shown last

function startingRoom(rooms) {
  const lit = rooms.find(r => r.name && r.devices.some(d => d.kind === 'light' && isActive(d)))
  return (lit ?? rooms[0])?.name
}

/** The home screen: the house, the selected room's devices and what happened lately. */
export default function HomeView({ home, isPhone, isAdmin, talk, onCloseTalk, onOpenChat, problems, onOpenWorkshop, input }) {
  const { rooms, scenes, asking, answer, press } = home

  const [picked, setPicked] = useState(() => localStorage.getItem(ROOM_KEY))
  if (rooms?.length > 0 && !rooms.some(r => r.name === picked)) setPicked(startingRoom(rooms))
  const room = rooms?.find(r => r.name === picked)
  const pick = (name) => {
    setPicked(name)
    localStorage.setItem(ROOM_KEY, name)
    if (isPhone) onCloseTalk() // it covers the room's devices there
  }

  const lit = room?.devices.filter(d => d.kind === 'light' && d.may_use && isActive(d)) ?? []
  const error = home.pressError || home.readError

  const conversation = talk && (
    <section className={styles.talk} aria-label="Alfred">
      <div className={styles.talkHeader}>
        <h2 className={styles.heading}>Alfred</h2>
        <button type="button" className={styles.link} onClick={onOpenChat}>Open the chat</button>
        <button type="button" className={styles.close} onClick={onCloseTalk} aria-label="Close"><X size={18} /></button>
      </div>
      {talk}
    </section>
  )

  return (
    <div className={styles.view}>
      <div className={styles.main}>
        <div className={styles.house}>
          {room && (
            <House rooms={rooms} selected={room.name} onSelect={pick} isNarrow={isPhone} isNight={home.isNight} />
          )}
          {rooms?.length === 0 && <p className={styles.empty}>There are no lights, switches or other devices in Home Assistant yet.</p>}
          {!rooms && error && <p className={styles.empty}>{error}</p>}
        </div>
        {isPhone && conversation}
        <div className={styles.ask}>
          {scenes.length > 0 && !(isPhone && conversation) && (
            <div className={styles.scenes} aria-label="Scenes">
              {scenes.map(scene => (
                <button key={scene.id} type="button" className={styles.scene} onClick={() => press([scene.id], 'turn_on')}>
                  <Clapperboard size={15} aria-hidden="true" /> {scene.name}
                </button>
              ))}
            </div>
          )}
          {input}
        </div>
      </div>

      <aside className={styles.side}>
        {!isPhone && conversation}
        {rooms && error && <p className={styles.error} role="alert">{error}</p>}
        {asking && <ActionConfirm key={asking.id} actions={[asking.text]} onAnswer={answer} />}
        {room && (
          <section>
            <div className={styles.roomHeader}>
              <h2 className={styles.roomName}>{room.name || 'Other devices'}</h2>
              {room.temperature !== null && <span className={styles.note}>{room.temperature}°</span>}
              {lit.length > 1 && (
                <button type="button" className={styles.allOff} onClick={() => press(lit.map(d => d.id), 'turn_off')}>
                  <LightbulbOff size={15} aria-hidden="true" /> Lights off
                </button>
              )}
            </div>
            {room.devices.length === 0 && <p className={styles.note}>Only sensors in here.</p>}
            {room.devices.map(device => (
              <DeviceRow key={device.id} device={device} name={nameIn(room.name, device.name)} onPress={press} />
            ))}
          </section>
        )}
        {problems > 0 && (
          <button type="button" className={styles.attention} onClick={onOpenWorkshop}>
            <TriangleAlert size={18} aria-hidden="true" />
            <span>{problems === 1 ? '1 automation needs a look' : `${problems} automations need a look`}</span>
            <ChevronRight size={18} aria-hidden="true" />
          </button>
        )}
        {isAdmin && rooms && <Activity changes={home.changes} />}
      </aside>
    </div>
  )
}
