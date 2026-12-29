//! Frame codecs and preambles.

use std::{io, num::NonZeroUsize, sync::Arc};

use bytes::{Buf, BufMut, Bytes, BytesMut};
use tokio_util::codec::{Decoder, Encoder};
use wireframe::{
    app::{Envelope, Handler, WireframeApp},
    codec::FrameCodec,
    serializer::{BincodeSerializer, Serializer},
    testkit::drive_with_partial_codec_frames,
};

// ANCHOR: codec-types
/// Two bytes of length, four bytes of tag, then the payload.
const HEADER_LEN: usize = 6;

#[derive(Debug, Clone)]
pub struct TaggedFrame {
    pub tag: u32,
    pub payload: Bytes,
}

#[derive(Clone)]
pub struct TagCodec {
    max_frame_length: usize,
    outgoing_tag: u32,
}

impl TagCodec {
    pub fn new(max_frame_length: usize) -> Self {
        Self {
            max_frame_length: max_frame_length.min(usize::from(u16::MAX)),
            outgoing_tag: 0,
        }
    }
}

pub struct TagDecoder {
    max_frame_length: usize,
}

impl Decoder for TagDecoder {
    type Item = TaggedFrame;
    type Error = io::Error;

    fn decode(&mut self, src: &mut BytesMut) -> io::Result<Option<TaggedFrame>> {
        if src.len() < HEADER_LEN {
            return Ok(None);
        }
        let len = usize::from(u16::from_be_bytes([src[0], src[1]]));
        if len > self.max_frame_length {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "frame too large",
            ));
        }
        if src.len() < HEADER_LEN + len {
            src.reserve(HEADER_LEN + len - src.len());
            return Ok(None);
        }
        src.advance(2);
        let tag = src.get_u32();
        let payload = src.split_to(len).freeze();
        Ok(Some(TaggedFrame { tag, payload }))
    }
}

pub struct TagEncoder {
    max_frame_length: usize,
}

impl Encoder<TaggedFrame> for TagEncoder {
    type Error = io::Error;

    fn encode(&mut self, frame: TaggedFrame, dst: &mut BytesMut) -> io::Result<()> {
        // The decoder refuses anything longer, so never write it.
        if frame.payload.len() > self.max_frame_length {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "frame too large",
            ));
        }
        let len = u16::try_from(frame.payload.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "payload too large"))?;
        dst.reserve(HEADER_LEN + frame.payload.len());
        dst.put_u16(len);
        dst.put_u32(frame.tag);
        dst.extend_from_slice(&frame.payload);
        Ok(())
    }
}
// ANCHOR_END: codec-types

// ANCHOR: codec-impl
impl FrameCodec for TagCodec {
    type Frame = TaggedFrame;
    type Decoder = TagDecoder;
    type Encoder = TagEncoder;

    fn decoder(&self) -> TagDecoder {
        TagDecoder {
            max_frame_length: self.max_frame_length,
        }
    }

    fn encoder(&self) -> TagEncoder {
        TagEncoder {
            max_frame_length: self.max_frame_length,
        }
    }

    fn frame_payload(frame: &TaggedFrame) -> &[u8] {
        &frame.payload
    }

    fn frame_payload_bytes(frame: &TaggedFrame) -> Bytes {
        frame.payload.clone()
    }

    fn wrap_payload(&self, payload: Bytes) -> TaggedFrame {
        TaggedFrame {
            tag: self.outgoing_tag,
            payload,
        }
    }

    fn correlation_id(frame: &TaggedFrame) -> Option<u64> {
        let _ = frame;
        None
    }

    fn max_frame_length(&self) -> usize {
        self.max_frame_length
    }
}
// ANCHOR_END: codec-impl

#[test]
fn the_defaults_are_small_and_explicit() {
    // ANCHOR: defaults
    let app: WireframeApp = WireframeApp::new().expect("builder");
    assert_eq!(app.codec().max_frame_length(), 1024);

    let roomier: WireframeApp = WireframeApp::new()
        .expect("builder")
        .buffer_capacity(64 * 1024)
        .read_timeout_ms(250);
    assert_eq!(roomier.codec().max_frame_length(), 64 * 1024);
    // ANCHOR_END: defaults
}

#[tokio::test]
async fn a_custom_codec_survives_one_byte_reads() {
    // ANCHOR: install
    let codec = TagCodec::new(4096);
    let echo: Handler<Envelope> = Arc::new(|_: &Envelope, _| Box::pin(async {}));
    let app: WireframeApp<_, _, Envelope, TagCodec> = WireframeApp::<BincodeSerializer>::new()
        .expect("builder")
        .with_codec(codec.clone())
        .route(1, echo)
        .expect("a route");
    // ANCHOR_END: install

    let request = Envelope::new(1, Some(9), b"vertex".to_vec());
    let wire = BincodeSerializer.serialize(&request).expect("encode");
    let one_byte = NonZeroUsize::new(1).expect("non-zero");
    let request_codec = TagCodec {
        outgoing_tag: 42,
        ..codec
    };
    let replies =
        drive_with_partial_codec_frames(app, &request_codec, vec![wire.clone()], one_byte)
            .await
            .expect("the app answers");
    assert_eq!(replies.len(), 1);
    assert_eq!(replies[0].tag, 0, "the server's codec resets the outer tag");
    assert_eq!(replies[0].payload.as_ref(), wire);
    let (response, used): (Envelope, usize) = BincodeSerializer
        .deserialize(&replies[0].payload)
        .expect("decode response envelope");
    assert_eq!(used, replies[0].payload.len());
    assert_eq!(
        response, request,
        "correlation and payload stay in the envelope"
    );
}

#[test]
fn the_encoder_keeps_to_the_frame_limit() {
    let codec = TagCodec::new(4);
    let mut encoder = codec.encoder();
    let mut dst = BytesMut::new();
    let at_limit = TaggedFrame {
        tag: 1,
        payload: Bytes::from_static(b"four"),
    };
    encoder
        .encode(at_limit, &mut dst)
        .expect("a frame at the limit");
    assert_eq!(dst.len(), HEADER_LEN + 4);

    let over = TaggedFrame {
        tag: 2,
        payload: Bytes::from_static(b"five!"),
    };
    assert!(encoder.encode(over, &mut dst).is_err());
    assert_eq!(dst.len(), HEADER_LEN + 4, "a refused frame writes nothing");
}

#[test]
fn the_tag_is_not_a_correlation_id() {
    let frame = TaggedFrame {
        tag: 42,
        payload: Bytes::from_static(b"payload"),
    };
    assert_eq!(TagCodec::correlation_id(&frame), None);
    assert_eq!(TagCodec::new(1024).wrap_payload(frame.payload).tag, 0);
}
