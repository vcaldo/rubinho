angular.module('beamng.apps').directive('rubinhoRecorder', function () {
  return {
    restrict: 'E',
    scope: {},
    template: `
      <div style="background:rgba(13,18,24,.92);color:white;padding:10px 12px;border-radius:6px;font:14px Roboto,sans-serif">
        <div style="display:flex;justify-content:space-between;font-size:12px;letter-spacing:1px">
          <b style="color:#ffb443">RUBINHO <span ng-if="lap.status === 'timing'" style="color:#ff6559">●</span></b>
          <span>{{lap.status === 'offline' ? 'OFFLINE' : lap.publish ? 'AUTO UPLOAD' : 'PRIVATE'}}</span>
        </div>
        <div style="margin:10px 0">{{lap.label}}</div>
        <div style="display:flex;gap:6px">
          <button ng-repeat="action in actions" ng-click="run(action)" ng-disabled="lap.status === 'offline'"
            style="flex:1;padding:7px 0;border:none;border-radius:3px;font-weight:bold;cursor:pointer;text-transform:capitalize"
            ng-style="{background: action === 'record' ? '#ffb443' : '#e1e6ea'}">{{action}}</button>
        </div>
      </div>`,
    link: function (scope) {
      const load = "extensions.load('rubinhoRecorder') extensions.rubinhoRecorder."
      scope.lap = { status: 'offline', label: 'Open Rubinho and enable MCP' }
      scope.actions = ['record', 'cancel', 'restart']
      scope.run = action => {
        if (scope.actions.includes(action)) bngApi.engineLua(load + "command('" + action + "')")
      }
      scope.$on('RubinhoStatus', (_, data) => scope.$evalAsync(() => { scope.lap = data }))
      bngApi.engineLua(load + 'refresh()')
    }
  }
})
