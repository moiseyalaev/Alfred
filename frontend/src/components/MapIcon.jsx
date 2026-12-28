import { Camera, Droplets, Gauge, PersonStanding, ShieldAlert, Thermometer, DoorOpen } from 'lucide-react'
import { DeviceIcon } from './DeviceRow'

const BY_CLASS = {
  motion: PersonStanding, occupancy: PersonStanding, presence: PersonStanding, moisture: Droplets, humidity: Droplets,
  temperature: Thermometer, door: DoorOpen, window: DoorOpen, opening: DoorOpen, garage_door: DoorOpen,
}
const BY_KIND = { camera: Camera, siren: ShieldAlert, alarm_control_panel: ShieldAlert, sensor: Gauge, binary_sensor: Gauge }

/** The icon of a device or a sensor on the map. */
export default function MapIcon({ device, ...place }) {
  let Icon = BY_KIND[device.kind]
  if (!Icon) return <DeviceIcon device={device} {...place} />
  if (['sensor', 'binary_sensor'].includes(device.kind)) Icon = BY_CLASS[device.device_class] ?? Icon
  return <Icon size={18} {...place} aria-hidden="true" />
}
