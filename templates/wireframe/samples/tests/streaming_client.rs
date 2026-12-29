//! A streamed reply end to end: a `route_response` handler on a
//! `WireframeServer`, a protocol that ends the stream, and a client that
//! reads rows until the terminator.

use std::sync::Arc;

use bytes::Bytes;
use futures::{StreamExt, stream};
use wireframe::{
    app::{Envelope, Packet, PacketParts, ResponseHandler, WireframeApp},
    client::WireframeClient,
    codec::{FrameCodec, LengthDelimitedFrameCodec},
    correlation::CorrelatableFrame,
    hooks::{ConnectionContext, WireframeProtocol},
    response::{FrameStream, Response},
    serializer::{BincodeSerializer, Serializer},
    server::WireframeServer,
};

const PLOT: u32 = 1;
const END_OF_STREAM: u32 = 0;

// ANCHOR: envelope
/// An envelope whose message ID 0 means "end of stream".
#[derive(bincode::Encode, bincode::BorrowDecode, Debug, Clone, PartialEq)]
struct Row {
    id: u32,
    correlation_id: Option<u64>,
    payload: Vec<u8>,
}

impl CorrelatableFrame for Row {
    fn correlation_id(&self) -> Option<u64> {
        self.correlation_id
    }

    fn set_correlation_id(&mut self, id: Option<u64>) {
        self.correlation_id = id;
    }
}

impl Packet for Row {
    fn id(&self) -> u32 {
        self.id
    }

    fn into_parts(self) -> PacketParts {
        PacketParts::new(self.id, self.correlation_id, self.payload)
    }

    fn from_parts(parts: PacketParts) -> Self {
        Self {
            id: parts.id(),
            correlation_id: parts.correlation_id(),
            payload: parts.into_payload(),
        }
    }

    fn is_stream_terminator(&self) -> bool {
        self.id == 0
    }
}
// ANCHOR_END: envelope

// ANCHOR: protocol
/// Ends every streamed reply with an envelope whose ID is 0.
struct Plotter;

impl WireframeProtocol for Plotter {
    type Frame = Bytes;
    type ProtocolError = ();

    fn stream_end_frame(&self, _context: &mut ConnectionContext) -> Option<Bytes> {
        // The terminator is written as it is, so it must be a whole codec frame.
        let end = Envelope::new(END_OF_STREAM, None, vec![]);
        let payload = BincodeSerializer.serialize(&end).ok()?;
        Some(LengthDelimitedFrameCodec::new(1024).wrap_payload(Bytes::from(payload)))
    }
}
// ANCHOR_END: protocol

// ANCHOR: handler
/// Answer a plot request with three rows.
fn plot() -> ResponseHandler<Envelope> {
    Arc::new(|_request: &Envelope, _| {
        Box::pin(async {
            let ops = ["move", "draw", "blank"]
                .map(|op| Ok(Envelope::new(PLOT, None, op.as_bytes().to_vec())));
            let frames: FrameStream<Envelope, ()> = stream::iter(ops).boxed();
            Response::Stream(frames)
        })
    })
}
// ANCHOR_END: handler

#[tokio::test]
async fn the_client_reads_rows_until_the_terminator() -> Result<(), Box<dyn std::error::Error>> {
    let app: WireframeApp = WireframeApp::new()?
        .route_response(PLOT, plot())?
        .with_protocol(Plotter);
    let server = WireframeServer::from_app(app).bind("127.0.0.1:0".parse()?)?;
    let addr = server.local_addr().expect("a bound address");
    let shutdown = server.spawn().await?;
    let mut client = WireframeClient::builder().connect(addr).await?;

    // ANCHOR: call
    let request = Row {
        id: 1,
        correlation_id: None,
        payload: b"vertex".to_vec(),
    };
    let mut rows = client.call_streaming::<Row>(request).await.expect("sent");

    let mut ops = Vec::new();
    while let Some(row) = rows.next().await {
        let row = row.expect("a correlated row");
        ops.push(String::from_utf8(row.payload).expect("text"));
    }
    // ANCHOR_END: call

    assert_eq!(ops, ["move", "draw", "blank"]);
    client.close().await;
    shutdown.stop();
    shutdown.drained().await?;
    Ok(())
}
