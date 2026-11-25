"use strict";

function studentSocket({body, signal}) {
  if (signal?.aborted) return Promise.reject(signal.reason);
  return new Promise((resolve, reject) => {
    const url = new URL("/api/chat/ws", location.origin);
    url.protocol = "wss:";
    const connection = new WebSocket(url);
    connection.binaryType = "arraybuffer";
    let controller, headersReceived = false, ended = false;
    function fail(error) {
      if (ended) return;
      ended = true;
      if (headersReceived) controller.error(error);
      else reject(error);
      connection.close();
    }
    const abort = () => fail(signal.reason || new DOMException("연결을 종료했습니다.", "AbortError"));
    signal?.addEventListener("abort", abort, {once: true});
    connection.onopen = () => connection.send(body);
    connection.onmessage = ({data}) => {
      if (ended) return;
      try {
        if (!headersReceived) {
          const {status, headers} = JSON.parse(data);
          const stream = new ReadableStream({
            start(reader) { controller = reader; },
            cancel() { ended = true; connection.close(); }
          });
          const response = new Response(stream, {status, headers});
          headersReceived = true;
          resolve(response);
        } else {
          if (!(data instanceof ArrayBuffer)) throw Error("응답 형식을 확인할 수 없습니다.");
          controller.enqueue(new Uint8Array(data));
        }
      } catch (error) { fail(error); }
    };
    connection.onerror = () => fail(Error("답변 서버에 연결하지 못했습니다."));
    connection.onclose = ({code}) => {
      signal?.removeEventListener("abort", abort);
      if (ended) return;
      if (!headersReceived || code !== 1000) { fail(Error("답변 연결이 중단됐습니다.")); return; }
      ended = true;
      controller.close();
    };
  });
}
