#define _GNU_SOURCE
#include <pthread.h>
#include "domicile_engine.h"
#include <sys/eventfd.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
struct DomicileEngine { DomicileEngineCallbacks callbacks; int fd; unsigned surface; unsigned pending; bool initial; bool opaque; pthread_t thread; };
static void* io_thread(void* unused) { while(1) sleep(100); return 0; }
static void wake(DomicileEngine* e) { uint64_t value=1; if(write(e->fd,&value,sizeof value)<0) abort(); }
static void trace(const char* type,unsigned surface,int x,int y,int w,int h,int opaque) { FILE* f=fopen(getenv("DOMICILE_OPACITY_TRACE"),"a"); if(!f)abort(); fprintf(f,"%s surface=%u crop=%d,%d,%d,%d opaque=%d\n",type,surface,x,y,w,h,opaque); fclose(f); }
DomicileEngine* domicile_engine_connect(const char* socket,DomicileEngineCallbacks callbacks) { DomicileEngine* e=calloc(1,sizeof *e); e->callbacks=callbacks;e->fd=eventfd(0,EFD_CLOEXEC|EFD_NONBLOCK); if(e->fd<0)abort();e->initial=true;if(pthread_create(&e->thread,0,io_thread,0))abort();if(pthread_setname_np(e->thread,"domicile-engine"))abort();wake(e);return e; }
void domicile_engine_destroy(DomicileEngine* e) { pthread_cancel(e->thread);pthread_join(e->thread,0);close(e->fd);free(e); }
int domicile_engine_fd(DomicileEngine* e) { return e->fd; }
void domicile_engine_dispatch(DomicileEngine* e) { uint64_t value;if(read(e->fd,&value,sizeof value)<0)abort();if(e->initial){e->initial=false;e->callbacks.compositing(e->callbacks.user_data,1);}if(e->pending){unsigned surface=e->pending;e->pending=0;e->callbacks.configure(e->callbacks.user_data,surface,100,100);} }
void domicile_input_configure(DomicileEngine* e,const char* config) {}
void domicile_pointers_configure(DomicileEngine* e,const DomicilePointerTarget* targets,uint32_t count) {}
void domicile_virtual_displays_configure(DomicileEngine* e,const DomicileVirtualDisplay* displays,uint32_t count) {}
void domicile_displays_configure_hdr(DomicileEngine* e,const DomicileHdrLayout* layout,uint32_t count) {}
DomicileSurfaceId domicile_surface_create(DomicileEngine* e,const char* app_id) {e->surface++;e->pending=e->surface;wake(e);return e->surface;}
void domicile_surface_destroy(DomicileEngine* e,DomicileSurfaceId surface) {}
void domicile_surface_set_color(DomicileEngine* e,DomicileSurfaceId surface,const DomicileColor* color) {}
void domicile_surface_set_opaque(DomicileEngine* e,DomicileSurfaceId surface,uint8_t opaque) {e->opaque=opaque;trace("SET_OPAQUE",surface,0,0,0,0,opaque);}
DomicileBufferId domicile_surface_import_shm(DomicileEngine* e,DomicileSurfaceId surface,const DomicileShmBuffer* buffer) {return 1;}
void domicile_surface_submit_transformed(DomicileEngine* e,DomicileSurfaceId surface,DomicileBufferId buffer,int32_t x,int32_t y,int32_t w,int32_t h,int32_t dx,int32_t dy,int32_t dw,int32_t dh,uint64_t box,DomicileBufferTransform turn) {trace("SUBMIT",surface,x,y,w,h,e->opaque);}
void domicile_surface_forget(DomicileEngine* e,DomicileSurfaceId surface,DomicileBufferId buffer) {}
void domicile_surface_set_children(DomicileEngine* e,DomicileSurfaceId surface,const DomicileSubsurface* children,uint32_t count) {}
void domicile_surface_redraw(DomicileEngine* e,DomicileSurfaceId surface) {trace("REDRAW",surface,0,0,0,0,e->opaque);}
