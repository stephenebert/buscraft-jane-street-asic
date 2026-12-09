`timescale 1ns/1ps
// Second simulator root. The protocol fixture only sees the DUT ports.
module annotate;
    string path;
    initial begin
        if (!$value$plusargs("SDF=%s", path)) $fatal(1, "missing SDF");
`ifdef SPI_FIXTURE
        $sdf_annotate(path, spi_edge_tb.dut);
`else
        $sdf_annotate(path, hx711_target_fixture.dut);
`endif
    end
endmodule
