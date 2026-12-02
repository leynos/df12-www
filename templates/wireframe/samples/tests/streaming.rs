//! Streaming responses, server pushes, sessions, and the connection actor.

use std::{sync::Arc, time::Duration};

use bytes::Bytes;
use futures::{StreamExt, TryStreamExt, stream};
use tokio_util::sync::CancellationToken;
use wireframe::{
    app::{Envelope, Packet, WireframeApp},
    client::WireframeClient,
    codec::{FrameCodec, LengthDelimitedFrameCodec},
    connection::ConnectionActor,
    push::PushQueues,
    response::Response,
    serializer::{BincodeSerializer, Serializer},
    server::WireframeServer,
    session::{ConnectionId, SessionRegistry},
};

const NEWS: u32 = 7;

#[derive(Debug, Clone, PartialEq)]
struct Vertex(u32);

#[tokio::test]
async fn a_stream_response_yields_every_frame() {
    // ANCHOR: stream
    let vertices = stream::iter((1..=3).map(|n| Ok(Vertex(n))));
    let response: Response<Vertex> = Response::Stream(Box::pin(vertices));

    let frames: Vec<Vertex> = response.into_stream().try_collect().await.expect("frames");
    assert_eq!(frames, vec![Vertex(1), Vertex(2), Vertex(3)]);
    // ANCHOR_END: stream
}

#[tokio::test]
async fn a_multi_packet_sender_waits_for_room() {
    // ANCHOR: multi-packet
    let (sender, response) = Response::<Vertex>::with_channel(2);

    let producer = tokio::spawn(async move {
        for n in 1..=5 {
            // `send` waits whenever the channel already holds two vertices.
            if sender.send(Vertex(n)).await.is_err() {
                return;
            }
        }
        // Dropping the last sender ends the response.
    });

    let frames: Vec<Vertex> = response.into_stream().try_collect().await.expect("frames");
    producer.await.expect("the producer finished");
    assert_eq!(frames.len(), 5);
    // ANCHOR_END: multi-packet
}

#[tokio::test]
async fn a_server_pushes_to_a_silent_client() -> Result<(), Box<dyn std::error::Error>> {
    // ANCHOR: server-push
    let registry = Arc::new(SessionRegistry::<Bytes>::new());
    let app: WireframeApp = WireframeApp::new()?
        .with_push_queues(
            PushQueues::<Bytes>::builder()
                .high_capacity(8)
                .low_capacity(32),
        )
        .with_session_registry(Arc::clone(&registry));
    let server = WireframeServer::from_app(app).bind("127.0.0.1:0".parse()?)?;
    let addr = server.local_addr().expect("a bound address");
    let shutdown = server.spawn().await?;

    // The client sends nothing. It waits to be told.
    let mut client = WireframeClient::builder().connect(addr).await?;
    while registry.active_ids().is_empty() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }

    // A push is a codec frame, so serialize the envelope and wrap it.
    let news = Envelope::new(NEWS, None, b"plot ready".to_vec());
    let payload = Bytes::from(
        BincodeSerializer
            .serialize(&news)
            .expect("an envelope encodes"),
    );
    let frame = LengthDelimitedFrameCodec::new(1024).wrap_payload(payload);
    for (_id, handle) in registry.active_handles() {
        handle.push_low_priority(frame.clone()).await?;
    }

    let received: Envelope = client.receive_envelope().await?;
    assert_eq!(received.payload_bytes(), b"plot ready");
    // ANCHOR_END: server-push
    client.close().await;
    shutdown.stop();
    shutdown.drained().await?;
    Ok(())
}

#[tokio::test]
async fn the_actor_drains_push_traffic_and_the_response() {
    // ANCHOR: actor
    let (queues, handle) = PushQueues::<Envelope>::builder()
        .high_capacity(8)
        .low_capacity(8)
        .build()
        .expect("valid capacities");

    handle
        .push_low_priority(Envelope::new(30, None, vec![]))
        .await
        .expect("queued");
    handle
        .push_high_priority(Envelope::new(10, None, vec![]))
        .await
        .expect("queued");

    let reply = stream::iter(vec![Ok(Envelope::new(20, Some(1), vec![]))]).boxed();
    let token = CancellationToken::new();
    let mut actor: ConnectionActor<Envelope, ()> =
        ConnectionActor::new(queues, handle, Some(reply), token);

    let mut out = Vec::new();
    actor.run(&mut out).await.expect("the actor drains");
    let mut ids: Vec<u32> = out.iter().map(Envelope::id).collect();
    ids.sort_unstable();
    assert_eq!(ids, vec![10, 20, 30]);
    // ANCHOR_END: actor
}

#[tokio::test]
async fn the_registry_holds_handles_weakly() {
    let (queues, handle) = PushQueues::<u8>::builder()
        .high_capacity(1)
        .low_capacity(1)
        .build()
        .expect("valid capacities");

    // ANCHOR: registry
    let registry: SessionRegistry<u8> = SessionRegistry::default();
    let id = ConnectionId::new(42);
    assert!(registry.insert(id, &handle), "the identifier was free");
    assert!(registry.get(&id).is_some());

    drop((queues, handle));
    assert!(
        registry.get(&id).is_none(),
        "a closed connection leaves no handle behind"
    );
    // ANCHOR_END: registry
}
