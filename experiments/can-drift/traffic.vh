// SPDX-License-Identifier: Apache-2.0
// Included by the original split TXD/RXD bench inside its capture interval.
begin : drift
    integer period_ps, late_ps, length, i, sampled;
    reg [63:0] bits;
    reg [43:0] retry_bits;
    reg retry_ok, value;
    time rise;
    if (!$value$plusargs("PERIOD=%d", period_ps) ||
        !$value$plusargs("LATE=%d", late_ps) ||
        !$value$plusargs("LENGTH=%d", length) ||
        !$value$plusargs("FRAME=%b", bits)) $fatal(1, "missing stimulus");

    // Seed 223#92 from the recorded session, so the pending reply is 555#37.
    `include "seed.vh"
    #(18*BIT_PS);

    // The peer wins at the first identifier bit. Measure the public strobe
    // and bit pins of engine 0, not internal state. No phase correction.
    sampled=$fopen("samples.csv","w");
    if (!sampled) $fatal(1,"samples");
    $fdisplay(sampled,"rise_ps,width_ps,bit");
    start_local();
    fork
        forever begin
            @(posedge driven[1]);
            rise=$time;
            #1; // Allow data and strobe on the same edge to settle.
            value=driven[2];
            @(negedge driven[1]);
            $fdisplay(sampled,"%0d,%0d,%b",rise-origin,$time-rise,value);
        end
        begin
            #(late_ps);
            for (i=length-1; i>=0; i=i-1) begin
                peer=bits[i];
                #(period_ps);
            end
            peer=1;
            #(8*BIT_PS); // Past ACK, before the node's automatic retry.
        end
    join_any
    disable fork;
    $fclose(sampled);

    // At nominal rate, ACK only an exact 555#37 retry (43 stuffed bits
    // plus CRC delimiter). Keep recording a malformed retry without ACK.
    @(negedge txd);
    retry_ok=1;
    for (i=43; i>=0; i=i-1) begin
        #(HALF);
        if (bus !== retry_bits[i]) retry_ok=0;
        #(HALF);
    end
    if (retry_ok) begin
        peer=0;
        #(BIT_PS);
        peer=1;
        #(18*BIT_PS);
        local_frame(1,1); // new trigger reveals the newest accepted byte
        #(10*BIT_PS);
    end
end
