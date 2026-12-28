"""Host execution of the EE05 consent gate and interrupted-reset recovery."""
from pathlib import Path
import subprocess
import tempfile
import unittest

MAIN = Path(__file__).resolve().parents[1] / "port/xiao_s3_ee05/main"


class OwnerTest(unittest.TestCase):
    def run_c(self, source):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "test"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I", str(MAIN),
                            "-x", "c", "-", "-o", str(exe)], input=source, text=True, check=True)
            subprocess.run([exe], check=True)

    def test_gate(self):
        self.run_c(r"""
#include <assert.h>
#include "owner_gate.h"
int main(void) {
    int session=0, other=0;
    owner_gate_t g = {.session=&session,.boot=7,.generation=12,.start=0,.action=36,.size=2,.data={1,9}};
    uint8_t data[] = {1,9};
    assert(owner_press(&g,0,2,false));
    assert(owner_press(&g,3000,2,true) && !g.approved);
    assert(owner_press(&g,3010,0,true));
    assert(owner_press(&g,3020,2,true));
    assert(owner_press(&g,5019,2,true) && !g.approved);
    assert(owner_press(&g,5020,2,true) && g.approved);
    assert(owner_matches(&g,&session,5020,7,12,36,data,2));
    assert(!owner_matches(&g,&other,5020,7,12,36,data,2));
    assert(!owner_matches(&g,&session,5020,8,12,36,data,2));
    assert(!owner_matches(&g,&session,5020,7,13,36,data,2));
    assert(!owner_matches(&g,&session,5020,7,12,34,data,2));
    assert(!owner_matches(&g,&session,60000,7,12,36,data,2));
    data[1]++;
    assert(!owner_matches(&g,&session,5020,7,12,36,data,2));
    assert(!owner_press(&g,5021,1,true));
    g=(owner_gate_t){.action=OWNER_RESET,.start=UINT32_MAX-100};
    assert(owner_press(&g,0,0,true));
    assert(owner_press(&g,10,2,true));
    assert(owner_press(&g,5009,2,true) && !g.approved);
    assert(owner_press(&g,5010,2,true) && g.approved);
}
""")

    def test_power_cut(self):
        reset = (MAIN / "owner_reset.c").read_text()
        self.run_c(r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
enum {ESP_OK, ESP_FAIL, ESP_ERR_NVS_NOT_FOUND, ESP_PARTITION_TYPE_DATA,
      ESP_PARTITION_SUBTYPE_DATA_SPIFFS, NVS_READONLY, NVS_READWRITE};
typedef int esp_err_t;
typedef const char *nvs_handle_t;
typedef struct {size_t address, size;} esp_partition_t;
static int pending, fail_at=-1, count, done;
static esp_partition_t storage = {0x940000,0x690000};
static int nvs_open(const char *s,int mode,nvs_handle_t *n){ *n=s;return 0; }
static int nvs_set_u8(nvs_handle_t n,const char *k,int v){pending=v;return 0;}
static int nvs_get_u8(nvs_handle_t n,const char *k,uint8_t *v){*v=pending;return pending?0:2;}
static int nvs_commit(nvs_handle_t n){return 0;}
static void nvs_close(nvs_handle_t n){}
static int nvs_erase_all(nvs_handle_t n){
    if(count++==fail_at)return ESP_FAIL;
    if(!strcmp(n,"body"))done|=1;
    else if(!strcmp(n,"body_apps"))done|=2;
    else if(!strcmp(n,"nimble_bond"))done|=4;
    else {assert(!strcmp(n,"ee05_reset") && done==7);pending=0;}
    return ESP_OK;
}
static const esp_partition_t *esp_partition_find_first(int t,int st,const char *s){
    assert(!strcmp(s,"storage"));return &storage;
}
static int esp_partition_erase_range(const esp_partition_t *p,size_t off,size_t size){
    assert(p==&storage && off+size<=p->size && size==65536);
    return count++==fail_at ? ESP_FAIL : ESP_OK;
}
static void vTaskDelay(int tick){}
""" + reset[reset.index("bool ee05_reset_schedule"):] + r"""
int main(void){
    assert(!ee05_reset_resume() && count==0);
    for(int i=0;i<105+4;i++){
        count=done=0;fail_at=i;
        assert(ee05_reset_schedule());
        assert(ee05_reset_resume()==ESP_FAIL && pending);
        count=0;fail_at=-1;
        assert(ee05_reset_resume()==ESP_OK && !pending && count==109);
        assert(ee05_reset_resume()==ESP_OK && count==109);
    }
    assert(ee05_reset_schedule());
    storage.address=0;count=0;
    assert(ee05_reset_resume()==ESP_FAIL && count==0 && pending);
}
""")


if __name__ == "__main__":
    unittest.main()
