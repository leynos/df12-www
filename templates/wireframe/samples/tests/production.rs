//! Running in production: workers, backoff, timeouts, shutdown, metrics.

use std::{io, sync::Arc, time::Duration};

use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    sync::oneshot,
};
use wireframe::{
    app::{Envelope, Handler, WireframeApp},
    metrics,
    serializer::{BincodeSerializer, Serializer},
    server::{BackoffConfig, ServerError, WireframeServer},
};

fn app() -> WireframeApp {
    WireframeApp::new().expect("builder").read_timeout_ms(250)
}

#[tokio::test]
async fn the_server_stops_when_asked() {
    // ANCHOR: server
    let backoff = BackoffConfig {
        initial_delay: Duration::from_millis(10),
        max_delay: Duration::from_secs(1),
    };
    let server = WireframeServer::new(app)
        .workers(4)
        .accept_backoff(backoff)
        .bind("127.0.0.1:0".parse().expect("a socket address"))
        .expect("bind");
    assert_eq!(server.worker_count(), 4);

    let (stop, stopped) = oneshot::channel::<()>();
    let running = tokio::spawn(server.run_with_shutdown(async {
        let _ = stopped.await;
    }));

    stop.send(()).expect("the server is listening for shutdown");
    running
        .await
        .expect("the server task joins")
        .expect("a clean stop");
    // ANCHOR_END: server
}

/// One request and its echo, so the connection is known to be live.
async fn round_trip(stream: &mut TcpStream) {
    let request = BincodeSerializer
        .serialize(&Envelope::new(1, Some(7), b"hi".to_vec()))
        .expect("encode");
    let header = u32::try_from(request.len()).expect("small").to_be_bytes();
    stream.write_all(&header).await.expect("a header");
    stream.write_all(&request).await.expect("a body");
    let mut len = [0; 4];
    stream.read_exact(&mut len).await.expect("a reply header");
    let mut reply = vec![0; usize::try_from(u32::from_be_bytes(len)).expect("fits")];
    stream.read_exact(&mut reply).await.expect("a reply body");
    assert_eq!(reply, request, "the default reply echoes the request");
}

fn echo_app() -> WireframeApp {
    let echo: Handler<Envelope> = Arc::new(|_: &Envelope, _| Box::pin(async {}));
    app().route(1, echo).expect("route 1")
}

#[tokio::test]
async fn stop_closes_an_idle_connection() {
    let server = WireframeServer::new(echo_app)
        .bind("127.0.0.1:0".parse().expect("a socket address"))
        .expect("bind");
    let addr = server.local_addr().expect("a bound address");
    let shutdown = server.spawn().await.expect("the application prepares");

    let mut quiet = TcpStream::connect(addr).await.expect("connect");
    round_trip(&mut quiet).await;

    // Longer than read_timeout_ms (250): the read timeout does not hang up.
    let mut byte = [0; 1];
    let still_open = tokio::time::timeout(Duration::from_millis(400), quiet.read(&mut byte)).await;
    assert!(
        still_open.is_err(),
        "an idle connection stays open while the server runs"
    );

    // ANCHOR: drain
    shutdown.stop();
    tokio::time::timeout(Duration::from_secs(5), shutdown.drained())
        .await
        .expect("a handler that never returns would hold up the drain")
        .expect("a clean stop");
    // ANCHOR_END: drain

    let mut rest = Vec::new();
    quiet
        .read_to_end(&mut rest)
        .await
        .expect("the server closes an idle connection");
    assert!(rest.is_empty());
}

#[tokio::test]
async fn a_failing_factory_stops_the_server_starting() {
    // ANCHOR: factory
    fn fallible_app() -> Result<WireframeApp, io::Error> {
        Err(io::Error::other("no configuration"))
    }

    let server = WireframeServer::new(fallible_app)
        .bind("127.0.0.1:0".parse().expect("a socket address"))
        .expect("bind");
    let refused = server.spawn().await;
    assert!(matches!(refused, Err(ServerError::FactoryBuild(_))));
    // ANCHOR_END: factory
}

#[derive(bincode::Encode, bincode::BorrowDecode)]
struct Hello {
    magic: [u8; 4],
}

#[tokio::test]
async fn a_silent_client_is_disconnected_at_the_preamble_deadline() {
    let server = WireframeServer::new(app)
        .with_preamble::<Hello>()
        .preamble_timeout(Duration::from_millis(50))
        .bind("127.0.0.1:0".parse().expect("a socket address"))
        .expect("bind");
    let addr = server.local_addr().expect("a bound address");
    let shutdown = server.spawn().await.expect("the application prepares");

    // A preamble is expected, and this client never sends one.
    let mut silent = TcpStream::connect(addr).await.expect("connect");
    let mut buffer = Vec::new();
    tokio::time::timeout(Duration::from_secs(5), silent.read_to_end(&mut buffer))
        .await
        .expect("the server hangs up at the preamble deadline")
        .expect("a clean close");
    assert!(buffer.is_empty(), "the server never speaks first");

    shutdown.stop();
    shutdown.drained().await.expect("a clean stop");
}

#[test]
fn metric_names_are_public_constants() {
    // ANCHOR: metrics
    assert_eq!(
        metrics::FRAMES_PROCESSED,
        "wireframe_frames_processed_total"
    );
    assert_eq!(
        metrics::DECODE_REJECTIONS,
        "wireframe_decode_rejections_total"
    );
    // ANCHOR_END: metrics
}
