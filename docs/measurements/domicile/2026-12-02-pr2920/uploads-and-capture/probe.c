#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <wayland-client.h>
#include "wlr-screencopy-unstable-v1-client-protocol.h"
static struct wl_output *output;
static struct zwlr_screencopy_manager_v1 *manager;
static unsigned advertised, outputs, shm_events, dma_events, done, failed;
static uint32_t formats[32], widths[32], heights[32], strides[32];
static void global(void *data, struct wl_registry *r, uint32_t name, const char *interface, uint32_t version) {
 (void)data;
 if (!strcmp(interface,"wl_output")) { outputs++; if (!output) output=wl_registry_bind(r,name,&wl_output_interface,1); }
 if (!strcmp(interface,"zwlr_screencopy_manager_v1")) { advertised=version; if(version>=3)manager=wl_registry_bind(r,name,&zwlr_screencopy_manager_v1_interface,3); }
}
static void gone(void *d,struct wl_registry*r,uint32_t n){(void)d;(void)r;(void)n;}
static const struct wl_registry_listener registry_listener={global,gone};
static void buffer(void*d,struct zwlr_screencopy_frame_v1*f,uint32_t fmt,uint32_t w,uint32_t h,uint32_t stride){(void)d;(void)f;if(shm_events<32){formats[shm_events]=fmt;widths[shm_events]=w;heights[shm_events]=h;strides[shm_events]=stride;}shm_events++;}
static void flags(void*d,struct zwlr_screencopy_frame_v1*f,uint32_t v){(void)d;(void)f;(void)v;}
static void ready(void*d,struct zwlr_screencopy_frame_v1*f,uint32_t hi,uint32_t lo,uint32_t ns){(void)d;(void)f;(void)hi;(void)lo;(void)ns;}
static void fail(void*d,struct zwlr_screencopy_frame_v1*f){(void)d;(void)f;failed=1;done=1;}
static void damage(void*d,struct zwlr_screencopy_frame_v1*f,uint32_t x,uint32_t y,uint32_t w,uint32_t h){(void)d;(void)f;(void)x;(void)y;(void)w;(void)h;}
static void dma(void*d,struct zwlr_screencopy_frame_v1*f,uint32_t fmt,uint32_t w,uint32_t h){(void)d;(void)f;(void)fmt;(void)w;(void)h;dma_events++;}
static void buffer_done(void*d,struct zwlr_screencopy_frame_v1*f){(void)d;(void)f;done=1;}
static const struct zwlr_screencopy_frame_v1_listener frame_listener={buffer,flags,ready,fail,damage,dma,buffer_done};
int main(void){
 struct wl_display *display=wl_display_connect(NULL);if(!display){fprintf(stderr,"cannot connect private display\n");return 2;}
 struct wl_registry *registry=wl_display_get_registry(display);wl_registry_add_listener(registry,&registry_listener,NULL);
 if(wl_display_roundtrip(display)<0||!manager||!output){fprintf(stderr,"required private globals missing\n");return 2;}
 struct zwlr_screencopy_frame_v1 *frame=zwlr_screencopy_manager_v1_capture_output(manager,0,output);zwlr_screencopy_frame_v1_add_listener(frame,&frame_listener,NULL);
 while(!done)if(wl_display_roundtrip(display)<0){fprintf(stderr,"private display disconnected\n");return 2;}
 printf("{\"advertised_manager_version\":%u,\"bound_version\":3,\"output_count\":%u,\"shm_buffer_events\":%u,\"dmabuf_events\":%u,\"buffer_done\":%s,\"failed\":%s,\"copy_requests\":0,\"pixels_requested\":false,\"offers\":[",advertised,outputs,shm_events,dma_events,done?"true":"false",failed?"true":"false");
 for(unsigned i=0;i<shm_events&&i<32;i++)printf("%s{\"format\":%u,\"width\":%u,\"height\":%u,\"stride\":%u}",i?",":"",formats[i],widths[i],heights[i],strides[i]);
 printf("],\"assert_exactly_one_shm_offer\":%s}\n",(!failed&&shm_events==1)?"true":"false");
 zwlr_screencopy_frame_v1_destroy(frame);zwlr_screencopy_manager_v1_destroy(manager);wl_output_destroy(output);wl_registry_destroy(registry);wl_display_disconnect(display);
 return !failed&&shm_events==1?0:1;
}
