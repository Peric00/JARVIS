// Fine points of light far behind the interface, in three depth layers. Each layer is one element with a
// repeating pattern that drifts upwards, so the browser moves three compositor layers instead of dozens
// of particles. That keeps the main thread free while the orb draws.
export default function Motes({ still }: { still: boolean }) {
  return (
    <div className="motes" data-still={still}>
      <i className="mote-layer far" />
      <i className="mote-layer mid" />
      <i className="mote-layer near" />
    </div>
  );
}
